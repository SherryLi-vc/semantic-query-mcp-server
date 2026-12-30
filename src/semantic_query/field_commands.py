"""Pure Docker Compose argv builders for field commands.

``field_run`` validates its inputs and returns a plain tuple of plain ``str``
argv elements. It performs no I/O, runs no processes, and never mutates or
echoes its inputs in error messages.
"""

import re

__all__ = ["field_run"]

_PREFIX = ("run", "--rm", "--no-deps", "-T", "--pull", "never")

_HEX64_RE = re.compile(r"[0-9a-f]{64}")
_INDEX_VERSION_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}")
_PROFILE_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")

_NO_TOKEN_ACTIONS = frozenset({"inspect", "backfill"})
_JOB_ACTIONS = frozenset({"status", "resume", "cancel", "retry-failed", "verify"})
_SNAPSHOT_ACTIONS = frozenset({"amend", "reconcile"})
_INDEX_ACTIONS = frozenset({"promote", "rollback"})


def field_run(action, profile, token=None):
    """Return the Docker Compose argv tuple for a field command.

    All results start with ``("run", "--rm", "--no-deps", "-T", "--pull",
    "never")``. ``serve`` targets the ``field-query`` service and takes no
    token. Every other action targets ``field-admin`` with ``action`` and
    ``--profile profile``; token-bearing actions append their flag and token
    (``--job``/``--snapshot``/``--since`` for a 64-char lowercase hex token,
    ``--index-version`` for an identifier-like token).

    Raises:
        ValueError: if ``action``, ``profile`` or ``token`` is missing,
            of the wrong type, malformed, or not permitted for the action.
            The message never includes the offending value.
    """
    if type(action) is not str or type(profile) is not str:
        raise ValueError("action and profile must be plain strings")
    if _PROFILE_RE.fullmatch(profile) is None:
        raise ValueError("profile has an invalid format")

    if action == "serve":
        _require_no_token(token)
        return _PREFIX + ("field-query",)

    if not (
        action in _NO_TOKEN_ACTIONS
        or action in _JOB_ACTIONS
        or action in _SNAPSHOT_ACTIONS
        or action in _INDEX_ACTIONS
        or action == "sync"
    ):
        raise ValueError("action is not supported")

    argv = _PREFIX + ("field-admin", action, "--profile", profile)

    if action in _NO_TOKEN_ACTIONS:
        _require_no_token(token)
        return argv

    if type(token) is not str:
        raise ValueError("token must be a plain string")

    if action in _JOB_ACTIONS:
        flag = "--job"
        pattern = _HEX64_RE
    elif action in _SNAPSHOT_ACTIONS:
        flag = "--snapshot"
        pattern = _HEX64_RE
    elif action == "sync":
        flag = "--since"
        pattern = _HEX64_RE
    else:
        flag = "--index-version"
        pattern = _INDEX_VERSION_RE

    if pattern.fullmatch(token) is None:
        raise ValueError("token has an invalid format")

    return argv + (flag, token)


def _require_no_token(token):
    if token is not None:
        raise ValueError("token is not permitted for this action")
