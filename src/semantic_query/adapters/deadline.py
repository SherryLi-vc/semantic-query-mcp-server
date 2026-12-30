"""An elapsed-time bound for one loopback HTTP exchange."""

from contextlib import contextmanager, suppress
import re
import socket
from threading import Timer
from time import monotonic


def timeout_seconds(value):
    if not re.fullmatch(r"[1-9][0-9]{0,5}", value) or int(value) > 150000:
        raise ValueError("SQ_MODEL_TIMEOUT_MS must be an integer from 1 to 150000")
    return int(value) / 1000


def _interrupt(handle):
    with suppress(OSError):
        handle.shutdown(socket.SHUT_RDWR)


@contextmanager
def exchange(connection, seconds):
    """Bound connection, request, response headers and body by one deadline."""
    end = monotonic() + seconds
    try:
        connection.connect()
        # http.client can detach its socket before a close-delimited read.
        # A duplicate stays attached to this exchange, never a recycled fd.
        with connection.sock.dup() as handle:
            remaining = end - monotonic()
            if remaining <= 0:
                raise TimeoutError
            alarm = Timer(remaining, _interrupt, args=(handle,))
            alarm.daemon = True
            alarm.start()
            try:
                if monotonic() >= end:
                    raise TimeoutError
                yield
            finally:
                alarm.cancel()
                alarm.join()
        # shutdown can look like a clean EOF even when the body is incomplete.
        if monotonic() >= end:
            raise TimeoutError
    except Exception:
        if monotonic() >= end:
            raise TimeoutError("local model deadline exceeded") from None
        raise
    finally:
        connection.close()
