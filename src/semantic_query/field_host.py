"""Single-principal, offline MCP session pinned to one promoted field index."""

from contextlib import ExitStack, closing, contextmanager
from itertools import combinations
from pathlib import Path

from mcp.server.fastmcp.server import Settings

from .dataset_profile import check, decode, load_profile, same_snapshot
from .field_activation import check_activation
from .field_api import FieldService, register
from .field_host_config import parse_host
from .field_pipeline import Encoder
from .field_recall import check_receipt
from .field_store import Store
from .mcp_boundary import SemanticMCP
from .recall_policy import enforce_recall
from .scope_proof import digest
from .sources.boundary import _contains
from .sources.snapshot import SnapshotRoot


class PinnedService(FieldService):
    def __init__(self, store, verify, snapshot):
        self.verify_host = verify
        self.snapshot = snapshot
        super().__init__(store)

    def _check(self):
        super()._check()
        self.verify_host()

    def _verify_source(self, response=None):
        # Serialize the mutable source stamp with page delivery and job admission.
        with self.lock:
            try:
                if response is not None and response["state"] == "DONE":
                    check(response["snapshot"] == self.snapshot)
                self.verify_host(source=True)
            except Exception:  # Never restore a handle after an observed policy loss.
                self._expire()
                raise ValueError("expired session") from None

    def _execute(self, key, request, progress):
        self._verify_source()
        return super()._execute(key, request, progress)

    def page(self, *args, **kwargs):
        with self.lock:
            response = super().page(*args, **kwargs)
            self._verify_source(response)
            return response


@contextmanager
def pinned_store(env):
    config = parse_host(env)
    keys = ("SQ_PROFILES", "SQ_TABLES", "SQ_INDEX_HOME", "SQ_FIELD_ASSETS")
    folders = [Path(config[k]) for k in keys]
    with ExitStack() as stack:
        roots = []
        for folder in folders:
            check(folder.resolve(strict=True) == folder)
            root = SnapshotRoot(folder)
            stack.callback(root.close)
            roots.append(root)
        for a, b in combinations(folders, 2):
            check(not _contains(a, b) and not _contains(b, a))
        profiles, data, state, assets = folders
        name = config["SQ_FIELD_PROFILE"]
        profile = load_profile(profiles, name)
        check(profile.pipeline.encoder == "fastembed")
        enforce_recall(
            config,
            vector=any("embed" in c.stages for c in profile.fields.values()),
            pin=profile.recall_sha256,
        )
        store = stack.enter_context(
            closing(
                Store(
                    data,
                    state,
                    profile,
                    config["SQ_PRINCIPAL"],
                    assets=str(assets),
                    readonly=True,
                )
            )
        )
        version = profile.index_version
        epoch = store.meta("epoch")
        stamps = []
        _, snapshot, rows, _ = store.current(on_image=stamps.append)
        store._audit_scope(rows)
        del rows, _
        profile_hash = digest(profile.model_dump())
        generation = store.db.execute("pragma data_version").fetchone()[0]

        def verify(*, source=False):
            for root in roots:
                root.verify()
            check(load_profile(profiles, name) == profile)
            check(store.db.execute("pragma data_version").fetchone()[0] == generation)
            row = store.db.execute(
                "select config,snap,verified from versions where v=?", (version,)
            ).fetchone()
            check(row is not None and store.completed_job(snapshot))
            if profile.recall_sha256:
                check_receipt(store, snapshot)
            check_activation(
                {
                    "scope": store.meta("scope"),
                    "profile_hash": digest(decode(row["config"])),
                    "active": store.meta("active"),
                    "epoch": store.meta("epoch"),
                    "snapshot": row["snap"],
                    "verified": row["verified"],
                },
                scope=store.scope,
                profile_hash=profile_hash,
                version=version,
                snapshot=snapshot,
                epoch=epoch,
            )

            if source:
                check(same_snapshot(data, profile, store.principal, snapshot, stamps))

        verify()
        yield store, verify, snapshot


@contextmanager
def local_client(env):
    env = env.copy()
    with pinned_store(env) as (store, verify, snapshot), ExitStack() as stack:
        profile = store.p
        assets = env["SQ_FIELD_ASSETS"]
        if any("embed" in c.stages for c in profile.fields.values()):
            store.encoder = Encoder(profile.pipeline, str(assets))
        service = stack.enter_context(closing(PinnedService(store, verify, snapshot)))
        Settings.model_rebuild()
        server = SemanticMCP("semantic-query-fields", log_level="WARNING")
        register(server, service)
        server.configure_inputs()
        verify()
        yield server, store, verify


@contextmanager
def session(env):
    with local_client(env) as (server, _, _):
        yield server
