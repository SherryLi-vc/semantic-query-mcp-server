"""POSIX test runner for CPython 3.11. No socketpair for asyncio wakeups."""

import asyncio
import io
import os


class _WakePipe(io.FileIO):
    # Match SelectorEventLoop's nonblocking wakeup interface.
    def recv(self, size):
        return os.read(self.fileno(), size)

    def send(self, data):
        return os.write(self.fileno(), data)


class PipeLoop(asyncio.SelectorEventLoop):
    def _make_self_pipe(self):
        reader, writer = os.pipe()
        self._ssock = _WakePipe(reader, "rb")
        self._csock = _WakePipe(writer, "wb")
        os.set_blocking(reader, False)
        os.set_blocking(writer, False)
        self._internal_fds += 1
        self._add_reader(reader, self._read_from_self)


class OfflinePolicy(asyncio.DefaultEventLoopPolicy):
    def new_event_loop(self):
        return PipeLoop()
