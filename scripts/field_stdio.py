"""Dedicated offline field MCP transport. No maintenance tools or gateway."""

import asyncio
import os
import socket
import sys
from pathlib import Path


def main():
    if not sys.flags.isolated:
        raise SystemExit("use the project interpreter with -I")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.offline_guard import guard
    from scripts.offline_loop import OfflinePolicy

    sys.addaudithook(guard)
    socket.has_ipv6 = False
    asyncio.set_event_loop_policy(OfflinePolicy())
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", SQ_QDRANT_MODE="memory"
    )
    try:
        from src.semantic_query.field_host import session

        with session(dict(os.environ)) as server:
            server.run(transport="stdio")
    except Exception:  # noqa: BLE001 - private host settings
        print(
            "Field service unavailable. Check approved assets, profile and promoted index.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
