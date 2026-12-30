"""Validate administrative switch combinations and return enabled CLI flags."""


_ACTIONS = frozenset(
    (
        "inspect",
        "backfill",
        "sync",
        "reconcile",
        "resume",
        "retry-failed",
        "status",
        "verify",
        "promote",
        "rollback",
        "amend",
        "cancel",
        "check",
        "serve",
    )
)
_FLAG_ORDER = (
    ("all_vectors", "--all-vectors"),
    ("coverage", "--coverage"),
    ("dry_run", "--dry-run"),
    ("tokenizer_preflight", "--tokenizer-preflight"),
    ("rule_preflight", "--rule-preflight"),
    ("sync_report", "--sync-report"),
    ("claims", "--claims"),
    ("failures", "--failures"),
)
_SWITCH_NAMES = frozenset(name for name, _ in _FLAG_ORDER)
_CONTROLS = frozenset(("stages", "batch_size", "max_tokens", "rate", "stop_after"))
_CONTROL_ACTIONS = frozenset(
    ("inspect", "backfill", "sync", "reconcile", "resume", "retry-failed")
)
_CHECKPOINT_ACTIONS = frozenset(("resume", "retry-failed"))


def admin_flags(action, switches, supplied):
    """Return enabled administrative flags after validating all arguments."""
    if (
        type(action) is not str
        or action not in _ACTIONS
        or type(switches) is not dict
        or type(supplied) is not set
    ):
        raise ValueError("invalid arguments")

    enabled = set()
    for name, value in switches.items():
        if (
            type(name) is not str
            or name not in _SWITCH_NAMES
            or type(value) is not bool
        ):
            raise ValueError("invalid arguments")
        if value:
            enabled.add(name)

    for name in supplied:
        if type(name) is not str or name not in _CONTROLS:
            raise ValueError("invalid arguments")

    if "all_vectors" in enabled and action not in {"verify", "promote", "rollback"}:
        raise ValueError("invalid arguments")

    if "coverage" in enabled or "failures" in enabled:
        if (
            action != "status"
            or ("coverage" in enabled and "failures" in enabled)
        ):
            raise ValueError("invalid arguments")

    if "claims" in enabled:
        if (
            action != "inspect"
            or "tokenizer_preflight" in enabled
            or "rule_preflight" in enabled
            or supplied
        ):
            raise ValueError("invalid arguments")

    if "dry_run" in enabled and action != "backfill":
        raise ValueError("invalid arguments")

    if enabled & {"tokenizer_preflight", "rule_preflight"}:
        if action != "inspect" and not (
            action == "backfill" and "dry_run" in enabled
        ):
            raise ValueError("invalid arguments")

    if "sync_report" in enabled:
        if action not in ("sync", "backfill") or "dry_run" in enabled:
            raise ValueError("invalid arguments")

    if supplied:
        if action not in _CONTROL_ACTIONS:
            raise ValueError("invalid arguments")
        if action in _CHECKPOINT_ACTIONS and "stages" in supplied:
            raise ValueError("invalid arguments")

    return tuple(flag for name, flag in _FLAG_ORDER if name in enabled)
