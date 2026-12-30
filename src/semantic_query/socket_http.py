import http.client
import math
import os
import socket
import stat
import unicodedata


class GatewayConnection(http.client.HTTPConnection):
    def __init__(self, socket_path, timeout):
        if type(socket_path) is not str or not socket_path.startswith("/"):
            raise ValueError("invalid socket path")
        components = socket_path[1:].split("/")
        if any(component in ("", ".", "..") for component in components):
            raise ValueError("invalid socket path")
        if "\\" in socket_path or any(
                unicodedata.category(character) == "Cc" for character in socket_path):
            raise ValueError("invalid socket path")
        try:
            path_size = len(socket_path.encode("utf-8"))
        except UnicodeEncodeError:
            raise ValueError("invalid socket path") from None
        if path_size > 103:
            raise ValueError("invalid socket path")
        if (type(timeout) not in (int, float) or timeout <= 0 or timeout > 150
                or not math.isfinite(timeout)):
            raise ValueError("invalid timeout")
        super().__init__("localhost", timeout=timeout)
        self.socket_path = socket_path

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def connect(self):
        if self.sock is not None:
            raise RuntimeError("connection is already active")
        if self._tunnel_host is not None:
            raise RuntimeError("tunneling is not supported")
        original = os.lstat(self.socket_path)
        if stat.S_ISLNK(original.st_mode) or not stat.S_ISSOCK(original.st_mode):
            raise OSError("gateway path is not a socket")
        unix_socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            unix_socket.settimeout(self.timeout)
            unix_socket.connect(self.socket_path)
            current = os.lstat(self.socket_path)
            if (not stat.S_ISSOCK(current.st_mode)
                    or (current.st_dev, current.st_ino)
                    != (original.st_dev, original.st_ino)):
                raise OSError("gateway socket changed during connection")
        except BaseException:
            unix_socket.close()
            raise
        self.sock = unix_socket
