"""Isolated path entry for the existing administrator CLI."""

import os
import sys
from pathlib import Path

if __name__ == "__main__":
    if not sys.flags.isolated:
        raise SystemExit("use the project interpreter with -I")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.offline_guard import guard

    sys.addaudithook(guard)
    import socket

    socket.has_ipv6 = False
    from scripts.sq import main

    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", SQ_QDRANT_MODE="memory"
    )
    if any(
        arg.startswith("--") and "--approved-gateway".startswith(arg)
        for arg in sys.argv[1:]
    ):
        raise SystemExit("field_admin operates offline only")
    sys.exit(main())
