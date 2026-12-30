"""Deny Python network and process operations during offline execution."""


def guard(event, args):
    if event.startswith(
        (
            "socket.",
            "subprocess.",
            "http.client.",
            "urllib.",
            "os.exec",
            "os.spawn",
            "os.fork",
            "os.posix_spawn",
            "os.system",
            "os.startfile",
        )
    ):
        raise PermissionError("offline regression boundary")
