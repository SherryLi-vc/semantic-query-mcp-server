"""Conservative, best-effort screening of text intended for a model."""

import re

_MAX_CHARACTERS = 65536
_FLAGS = re.IGNORECASE | re.VERBOSE
_PATTERNS = tuple(
    re.compile(pattern, _FLAGS)
    for pattern in (
        r'''
        \bauthorization["']?\s*[:=]\s*(?:["']\s*)?
        (?:bearer|basic)\s+[^\s,;"']+
        ''',
        r'''\bbearer\s+[A-Za-z0-9._~+/=-]{8,}''',
        r'''\bbasic\s+(?:[A-Za-z0-9+/]{4}){3,}={0,2}(?![A-Za-z0-9+/=])''',
        r'''
        (?<![A-Za-z0-9_-])["']?
        (?:
            (?:access|refresh|id|auth|api)[_-]?token
            |token
            |api[ _-]?key
            |password
            |(?:client[_-])?secret
        )
        ["']?\s*[:=]\s*
        (?:"[^"\r\n]+"|'[^'\r\n]+'|[^\s,;}\]"']+)
        ''',
        r'''-----BEGIN\ (?:RSA\ |EC\ |DSA\ |OPENSSH\ |ENCRYPTED\ )?PRIVATE\ KEY-----''',
        r'''\b[a-z][a-z0-9+.-]{0,31}://[^\s/@]+@''',
        r'''
        (?<![A-Za-z0-9_-])
        [A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}
        (?![A-Za-z0-9_-])
        ''',
    )
)


def guard_text(text: str) -> None:
    """Raise ValueError for invalid input or likely credentials; never echo text."""
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    if len(text) > _MAX_CHARACTERS:
        raise ValueError("text exceeds 65536 characters")
    if any(pattern.search(text) for pattern in _PATTERNS):
        raise ValueError("potentially sensitive text")
