from contextlib import contextmanager
import fcntl
import hashlib
import os
import stat
import threading


_guard = threading.Lock()
_active = set()


def _encode_part(value):
    if value is None:
        return b"\x00"
    if not isinstance(value, str):
        raise TypeError("tenant and key must be strings or None")
    encoded = value.encode("utf-8")
    return b"\x01" + len(encoded).to_bytes(8, "big") + encoded


def _open_lock(folder, binding):
    name = hashlib.sha256(binding).hexdigest()
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
    try:
        descriptor = os.open(folder / name, flags, 0o600)
    except OSError as error:
        raise ValueError("cannot safely open scan lock file") from error
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != os.geteuid()
            or metadata.st_nlink != 1
            or stat.S_IMODE(metadata.st_mode) != 0o600
        ):
            raise ValueError("unsafe scan lock file")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("scan is already in progress") from error
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


@contextmanager
def claim_scan(folder, tenant, key):
    """Exclusively claim a continuation for the duration of a scan."""
    if key is None:
        yield
        return
    if not isinstance(key, str) or not key:
        raise ValueError("key must be None or a nonempty string")

    binding = _encode_part(tenant) + _encode_part(key)
    with _guard:
        if binding in _active:
            raise ValueError("scan is already in progress")
        _active.add(binding)

    descriptor = None
    try:
        if folder is not None:
            descriptor = _open_lock(folder, binding)
        yield
    finally:
        try:
            if descriptor is not None:
                os.close(descriptor)
        finally:
            with _guard:
                _active.remove(binding)
