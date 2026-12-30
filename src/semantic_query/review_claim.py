from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import stat

from .scan_lock import claim_scan


def _validate_key(key):
    if type(key) is not str:
        raise TypeError("key must be a plain string")
    if len(key) != 64 or any(character not in "0123456789abcdef" for character in key):
        raise ValueError("key must be 64 lowercase hexadecimal characters")


def _directory_identity(folder):
    if not isinstance(folder, Path):
        raise TypeError("folder must be a pathlib.Path")
    if not folder.is_absolute():
        raise ValueError("folder must be absolute")
    try:
        metadata = folder.lstat()
    except OSError as error:
        raise ValueError("folder must be an existing private directory") from error
    if not stat.S_ISDIR(metadata.st_mode):
        raise ValueError("folder must be a directory and not a symlink")
    if metadata.st_uid != os.geteuid():
        raise ValueError("folder must be owned by the effective user")
    if stat.S_IMODE(metadata.st_mode) & 0o077:
        raise ValueError("folder must not grant group or other permissions")
    return metadata.st_dev, metadata.st_ino


@contextmanager
def claim_review(folder, key):
    """Claim a review slot, returning whether the claim was acquired."""
    _validate_key(key)
    identity = _directory_identity(folder)
    tenant = f"review-v1:{identity[0]}:{identity[1]}"

    with ExitStack() as stack:
        try:
            stack.enter_context(claim_scan(folder, tenant, key[:3]))
        except ValueError as error:
            if error.args != ("scan is already in progress",):
                raise
        else:
            if _directory_identity(folder) != identity:
                raise ValueError("folder identity changed while acquiring review claim")
            yield True
            return
        yield False
