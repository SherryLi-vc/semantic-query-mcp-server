"""Absolute, isolated stdio entry point for hosts with an unrelated working directory."""

import os
import sys
from pathlib import Path

if __name__ == "__main__":
    if not sys.flags.isolated:
        raise SystemExit("use the project interpreter with -I")
    root = Path(os.environ["SQ_DATA_ROOT"])
    if not root.is_absolute():
        raise SystemExit("SQ_DATA_ROOT must be absolute")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from src.semantic_query.mcp_server import create_server

    create_server(root).run(transport="stdio")
