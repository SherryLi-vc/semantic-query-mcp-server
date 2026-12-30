"""Strict non-streaming, single-answer transport contract for the local adapter."""

import json
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from ..sources.records import _object_without_duplicate_keys, _reject_constant

CONTRACT = "local-chat-1"
MAX_OUTPUT = 262144


class _Part(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", hide_input_in_errors=True)
    error: None = None


class _Message(_Part):
    role: Literal["assistant"]
    content: str = Field(min_length=1)
    refusal: None = None
    function_call: None = None
    tool_calls: Optional[list[object]] = Field(default=None, max_length=0)


class _Choice(_Part):
    index: int = Field(ge=0, le=0)
    finish_reason: Literal["stop"]
    message: _Message
    delta: None = None


class _Completion(_Part):
    model: str
    choices: list[_Choice] = Field(min_length=1, max_length=1)


def strict_json(text):
    doc = json.loads(
        text,
        object_pairs_hook=_object_without_duplicate_keys,
        parse_constant=_reject_constant,
    )
    # Reject float overflow and unpaired Unicode surrogates, even in ignored metadata.
    json.dumps(doc, allow_nan=False, ensure_ascii=False).encode("utf-8")
    return doc


def decode_completion(body, expected):
    try:
        if (
            type(body) is not bytes
            or len(body) > MAX_OUTPUT
            or type(expected) is not str
            or not expected.strip()
        ):
            raise ValueError
        envelope = _Completion.model_validate(strict_json(body.decode("utf-8")))
        if envelope.model != expected:
            raise ValueError
        content = envelope.choices[0].message.content
        if not content.strip():
            raise ValueError
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError("invalid local completion") from None
    try:
        if not isinstance(strict_json(content), dict):
            raise ValueError
    except json.JSONDecodeError:
        # Only inner syntax failures can trigger the planner's bounded repair.
        raise json.JSONDecodeError("invalid local JSON content", "", 0) from None
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError("invalid local object") from None
    return content


def read_completion(response, expected):
    lengths = response.headers.get_all("Content-Length", [])
    transfers = response.headers.get_all("Transfer-Encoding", [])
    if (
        len(lengths) > 1
        or len(transfers) > 1
        or (lengths and transfers)
        or (transfers and transfers[0].lower() != "chunked")
        or len(response.headers.get_all("Content-Type", [])) != 1
        or response.headers.get_content_type() != "application/json"
    ):
        raise ValueError("invalid completion headers")
    body = response.read(MAX_OUTPUT + 1)
    if lengths and lengths[0] != str(len(body)):
        raise ValueError("incomplete local completion")
    return decode_completion(body, expected)
