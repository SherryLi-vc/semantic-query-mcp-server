import re
from pathlib import PurePosixPath

from .recall_policy import policy_env

_PATH_KEYS = (
    "SQ_PROFILES",
    "SQ_TABLES",
    "SQ_INDEX_HOME",
    "SQ_FIELD_ASSETS",
)
_REQUIRED_KEYS = _PATH_KEYS + ("SQ_PRINCIPAL", "SQ_FIELD_PROFILE")
_PROFILE_PATTERN = re.compile(r"[a-zA-Z0-9_-]+")


def _invalid():
    raise ValueError("invalid host configuration")


def _has_forbidden_character(value):
    for character in value:
        codepoint = ord(character)
        if codepoint < 0x20 or codepoint == 0x7F or 0xD800 <= codepoint <= 0xDFFF:
            return True
    return False


def _parse_path(value):
    if (
        not value.startswith("/")
        or value.startswith("//")
        or value == "/"
        or value.endswith("/")
        or "//" in value
    ):
        _invalid()

    components = value[1:].split("/")
    if any(component in ("", ".", "..") for component in components):
        _invalid()

    path = PurePosixPath(value)
    if not path.is_absolute() or path.anchor != "/" or path.parts != ("/", *components):
        _invalid()
    return path


def parse_host(env):
    """Validate host configuration and return only its required values."""
    if type(env) is not dict:
        _invalid()
    if any(type(key) is not str for key in env):
        _invalid()

    result = {}
    for key in _REQUIRED_KEYS:
        if key not in env:
            _invalid()
        value = env[key]
        if (
            type(value) is not str
            or not value
            or value != value.strip()
            or _has_forbidden_character(value)
        ):
            _invalid()
        result[key] = value

    if _PROFILE_PATTERN.fullmatch(result["SQ_FIELD_PROFILE"]) is None:
        _invalid()

    paths = {key: _parse_path(result[key]) for key in _PATH_KEYS}
    path_items = tuple(paths.items())
    for index, (first_key, first_path) in enumerate(path_items):
        first_parts = first_path.parts
        for second_key, second_path in path_items[index + 1 :]:
            second_parts = second_path.parts
            common_length = min(len(first_parts), len(second_parts))
            if first_parts[:common_length] == second_parts[:common_length]:
                _invalid()

    result.update(policy_env(env))
    return result
