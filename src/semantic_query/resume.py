"""Opt-in trusted private local state. No raw records, model input or secrets saved."""

import os, re, json, hashlib, secrets
from copy import deepcopy
from pathlib import Path
from .checkpoint import Checkpoints
from .cursor_probe import reconcile
from .closed_cursor import close_state, read_closed
from .state_binding import StateFile, CheckedLedger, CheckedBudget
from .quota_ledger import QuotaLedger
from .quota_ticket import CombinedBudget
from .gates import Scan
from .adapters.lotus_adapter import PROMPT_VERSION
from .adapters.chat_response import CONTRACT
from .page_commitment import VERSION as AUDIT_VERSION
from .audit_chain import GENESIS
from .runtime_source import RUNTIME_SOURCE_SHA256
from contextlib import contextmanager
from threading import RLock
from .cursor_validation import validate_cursor
from .scan_lock import claim_scan
from .supplement import combine, restore
from .scope_proof import digest


def private_store(root):
    path = os.environ.get("SQ_STATE_DIR")
    if not path:
        return None, None, "local"
    tenant = os.environ.get("SQ_TENANT", "")
    if not tenant.strip():
        raise ValueError("explicit SQ_TENANT required")
    folder = Path(path).resolve(strict=True)
    st = folder.stat()
    if (
        not folder.is_dir()
        or st.st_mode & 0o077
        or st.st_uid != os.getuid()
        or folder.is_relative_to(root)
        or root.is_relative_to(folder)
    ):
        raise ValueError("use a private state directory separate from data")
    state = StateFile(folder, st)
    return Checkpoints(state.connect(), tenant), state, tenant


class Sessions:
    def __init__(self, root, private_check=None):
        self.runtime_source = RUNTIME_SOURCE_SHA256
        self.root = root
        self.private_check = private_check
        self.store, self.state, self.tenant = private_store(root)
        self.folder = self.state.folder if self.state else None
        self.check()
        self.guard = RLock()
        self.scans = {}
        self.window = None
        self.retry = os.environ.get("SQ_RETRY_INTERRUPTED")

    def check(self):
        if self.private_check:
            self.private_check()
        if self.state:
            self.state.check()

    def configure_budget(self, local):
        window = os.environ.get("SQ_BUDGET_WINDOW")
        cap = os.environ.get("SQ_TENANT_MAX_CALLS")
        if window is None and cap is None:
            return CheckedBudget(local, self.check)
        if (
            not self.store
            or not window
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", window)
            or not cap
            or not re.fullmatch(r"[0-9]{1,10}", cap)
        ):
            raise ValueError(
                "tenant quota requires private state, explicit window and cap"
            )
        self.window = window
        self.check()
        ledger = QuotaLedger(self.state.connect(), self.tenant, window, int(cap))
        self.check()
        return CheckedBudget(
            CombinedBudget(local, CheckedLedger(ledger, self.check)), self.check
        )

    def _load(self, key, signature):
        with self.guard:
            self.check()
            return (
                self.store.load(key, signature)
                if self.store
                else deepcopy(self.scans.get(key))
            )

    @contextmanager
    def start(
        self,
        dataset,
        records,
        sha,
        plan,
        model,
        key,
        offset,
        reviewer=None,
        *,
        route=None,
        rank=None,
        scope_digest=None,
        probe=None,
    ):
        if probe is not None and (not self.store or key is None):
            raise ValueError("unknown scan")
        scope = str(self.root) if self.store else dataset
        if scope_digest is not None:
            scope = ["scope-1", scope, scope_digest]
        signature = hashlib.sha256(
            json.dumps(
                [
                    "scan-3" if self.window is None else ["scan-4", self.window],
                    route,
                    scope,
                    sha,
                    plan,
                    reviewer,
                    model.model,
                    getattr(model, "port", None),
                    PROMPT_VERSION,
                    CONTRACT,
                    AUDIT_VERSION,
                    self.runtime_source,
                ],
                sort_keys=True,
            ).encode()
        ).hexdigest()
        scan = Scan(records, sha, plan)
        # Only allocate lock files for known cursors. Re-read under ownership
        # because a different process may have advanced between check and claim.
        if key is not None:
            if not re.fullmatch(signature + r"\.[0-9a-f]{32}", key) or not self._load(
                key, signature
            ):
                raise ValueError("unknown scan or changed plan")
        supplement = bool(route and "lexical_recall" in route)
        self.check()
        with claim_scan(self.folder, self.tenant, key):
            revision = 0
            scan.interrupted = None
            scan.review_states = {}
            scan.tail = scan.event_tail = GENESIS
            if key is None:
                if not self.store and len(self.scans) >= 16:
                    raise ValueError("open scan limit")
                key = signature + "." + secrets.token_hex(16)
                if plan["search_mode"] == "hybrid":
                    if rank is None:
                        raise ValueError("hybrid ranker required")
                    ranked = rank()
                    if supplement:
                        ranked, scan.supplement = combine(
                            records, scan.scope, ranked, route
                        )
                    scan.freeze_candidates(ranked)
            else:
                saved = self._load(key, signature)
                if not saved:
                    raise ValueError("unknown scan")
                revision, state = saved
                interrupted = "inflight" in state
                if probe is not None and state.get("cursor") is None:
                    hybrid = plan["search_mode"] == "hybrid"
                    size = len(scan.scope)
                    base = min(size, route["candidate_limit"]) if hybrid else size
                    extra = (
                        min(size - base, route["lexical_recall"]["max_extra"])
                        if supplement
                        else 0
                    )
                    end, tail, event_tail, terminal = read_closed(
                        state, size=base, hybrid=hybrid, extra=extra
                    )
                    self.check()
                    yield reconcile(
                        probe,
                        cursor=end,
                        tail=tail,
                        event_tail=event_tail,
                        terminal=terminal,
                        interrupted=False,
                    )
                    return
                if interrupted:
                    state = state.copy()
                    nonce = state.pop("inflight")
                    if (
                        not self.store
                        or not isinstance(nonce, str)
                        or not re.fullmatch("[0-9a-f]{32}", nonce)
                    ):
                        raise ValueError("invalid interruption marker")
                    if nonce != self.retry:
                        scan.interrupted = nonce
                if plan["search_mode"] == "hybrid":
                    ranking = state.get("ranking")
                    if (
                        not isinstance(ranking, list)
                        or not all(isinstance(x, str) for x in ranking)
                        or len(ranking)
                        > route["candidate_limit"]
                        + (route["lexical_recall"]["max_extra"] if supplement else 0)
                    ):
                        raise ValueError("invalid candidate checkpoint")
                    scan.freeze_candidates(ranking)
                    if supplement:
                        state = state.copy()
                        scan.supplement = restore(
                            records,
                            scan.scope,
                            ranking,
                            route,
                            state.pop("base_count", None),
                        )
                        if state.pop("supplement_sha256", None) != digest(
                            [ranking, scan.supplement]
                        ):
                            raise ValueError("changed lexical recall checkpoint")
                state = state.copy()
                event_tail = state.pop("event_tail", None)
                if not isinstance(event_tail, str) or not re.fullmatch(
                    "[a-f0-9]{64}", event_tail
                ):
                    raise ValueError("invalid count-event checkpoint")
                scan.event_tail = event_tail
                validate_cursor(
                    state,
                    scan.expected,
                    hybrid=scan.mode == "hybrid",
                    review=reviewer is not None,
                )
                # A saved prefix always contains at least one committed page.
                if GENESIS in (event_tail, state["tail"]):
                    raise ValueError("missing committed page digest")
                for rid, review in state["reviews"].items():
                    if state["outcomes"][rid] == "ERROR":
                        if review != {"status": "NOT_EVALUATED"}:
                            raise ValueError("inconsistent failed primary review")
                    elif "execution_status" in review and review != {
                        "status": "REVIEW_REQUIRED",
                        "execution_status": "ERROR",
                    }:
                        raise ValueError("invalid secondary execution marker")
                cursor = state["cursor"]
                scan.review_states = state["reviews"].copy()
                scan.tail = state["tail"]
                scan.outcomes = state["outcomes"]
                scan.next_offset = cursor
                if probe is not None:
                    # Retry permission must not hide an interrupted attempt from a reader.
                    self.check()
                    yield reconcile(
                        probe,
                        cursor=cursor,
                        tail=scan.tail,
                        event_tail=scan.event_tail,
                        terminal=None,
                        interrupted=interrupted,
                    )
                    return
            scan.check_offset(offset)

            def commit(*, begin=False, cancelled=False):
                nonlocal revision
                if begin and (not self.store or not revision):
                    return
                if begin and scan.interrupted:
                    raise ValueError("interrupted page requires explicit retry")
                state = dict(
                    cursor=scan.next_offset,
                    ranking=scan.expected
                    if scan.mode == "hybrid" and scan.next_offset is not None
                    else None,
                    reviews=scan.review_states if scan.next_offset is not None else {},
                    tail=scan.tail,
                    event_tail=scan.event_tail,
                    outcomes=scan.outcomes if scan.next_offset is not None else {},
                )
                if supplement and scan.next_offset is not None:
                    state["base_count"] = scan.supplement["base_count"]
                    state["supplement_sha256"] = digest(
                        [scan.expected, scan.supplement]
                    )
                with self.guard:
                    if self.store:
                        self.check()
                        if scan.next_offset is None and scan.outcomes:
                            state = close_state(
                                len(scan.outcomes),
                                scan.tail,
                                scan.event_tail,
                                cancelled,
                            )
                        if begin:
                            state["inflight"] = secrets.token_hex(16)
                        revision = self.store.save(key, signature, revision, state)
                        self.check()
                    elif scan.next_offset is None:
                        self.scans.pop(key, None)
                    else:
                        self.scans[key] = (revision + 1, deepcopy(state))

            yield scan, key, commit
