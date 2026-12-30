"""Validation and refresh helpers for image identity stamps."""

from dataclasses import dataclass
from hashlib import sha256


__all__ = ("ImageStamp", "refresh_image")


def _is_hex64(value):
    """Return whether value is exactly a lowercase hexadecimal string."""
    return (
        type(value) is str
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _read_bytes(read):
    """Read and validate one exact built-in bytes value."""
    value = read()
    if type(value) is not bytes:
        raise ValueError("invalid read result")
    return value


@dataclass(frozen=True, slots=True)
class ImageStamp:
    """A verified image digest bound to a context and scoped pin."""

    context: str
    pin: str
    image: str

    def __post_init__(self):
        if not all(_is_hex64(value) for value in (self.context, self.pin, self.image)):
            raise ValueError("invalid image stamp")


def refresh_image(stamp, *, context, pin, read, project):
    """Return a verified refreshed stamp, the original stamp, or None."""
    if type(stamp) is not ImageStamp:
        raise ValueError("invalid image stamp")
    if not _is_hex64(context) or not _is_hex64(pin):
        raise ValueError("invalid image identity")
    if stamp.context != context or stamp.pin != pin:
        raise ValueError("image identity mismatch")
    if not callable(read) or not callable(project):
        raise ValueError("invalid callback")

    first_bytes = _read_bytes(read)
    first_digest = sha256(first_bytes).hexdigest()
    if first_digest == stamp.image:
        return stamp

    scoped_pin = project(first_bytes)
    if not _is_hex64(scoped_pin):
        raise ValueError("invalid project result")
    if scoped_pin != pin:
        return None

    second_bytes = _read_bytes(read)
    if sha256(second_bytes).hexdigest() != first_digest:
        return None

    return ImageStamp(context=context, pin=pin, image=first_digest)
