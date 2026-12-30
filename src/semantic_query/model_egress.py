"""Conservative outbound checks. Never rewrite the text used for evidence."""

import re
from unicodedata import normalize
from urllib.parse import unquote

from .privacy import guard_text as original_check

# Match suffixes such as X-Api-Key and db_password, without matching "token_count".
_ASSIGNMENT = re.compile(
    r"""(?<![a-z0-9])(?:
        (?:proxy[-_])?authorization|(?:set[-_])?cookie
        |(?:access|refresh|id|auth|api|session)[ _-]?token
        |token|api[ _-]?key|session[ _-]?id|jsessionid
        |password|passwd|pwd|secret|access[ _-]?key[ _-]?id
        |密码|口令|密钥|令牌|会话标识
    )["']?\s*[:=]\s*(?:["'][^"'\r\n]+|[^\s,;}\]"'])""",
    re.I | re.X,
)
_ESCAPED = re.compile(r"""\\(?:u([a-fA-F0-9]{4})|(["'\\/])|[nrt])""")
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))


def _unescape(match):
    point, literal = match.groups()
    return chr(int(point, 16)) if point else literal or " "


def guard_text(text):
    original_check(text)
    # At most two nested encodings. Each inspection remains bounded by the original guard.
    for depth in range(3):
        if _ASSIGNMENT.search(text):
            raise ValueError("potentially sensitive text")
        if depth == 2:
            return
        decoded = text
        if "%" in decoded:
            decoded = unquote(decoded)
        if "\\" in decoded:
            decoded = _ESCAPED.sub(_unescape, decoded)
        decoded = normalize("NFKC", decoded).translate(_INVISIBLE)
        if decoded == text:
            return
        original_check(decoded)
        text = decoded


def check_messages(messages):
    """Only the text-only schema understood by the local adapter may be sent."""
    if type(messages) is not list or not messages:
        raise ValueError("invalid model messages")
    for item in messages:
        if (
            type(item) is not dict
            or set(item) != {"role", "content"}
            or item["role"] not in ("system", "user", "assistant")
            or type(item["content"]) is not str
        ):
            raise ValueError("invalid model message")
        guard_text(item["content"])
