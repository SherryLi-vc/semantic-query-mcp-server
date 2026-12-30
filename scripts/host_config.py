"""Emit a local MCP host configuration to stdout. Never persist credentials."""

import argparse
import json
import os
import sys
from pathlib import Path

from src.semantic_query.sources.boundary import REPO as ROOT
from src.semantic_query.sources.boundary import data_root


def config(root):
    root = data_root(root)
    return {
        "mcpServers": {
            "semantic-query": {
                "command": str(Path(sys.executable).absolute()),
                "args": ["-I", "-B", str(ROOT / "scripts/stdio_server.py")],
                "env": {"SQ_DATA_ROOT": str(root)},
            }
        }
    }


def field_config(env):
    from src.semantic_query.field_host_config import parse_host

    return {
        "mcpServers": {
            "semantic-query-fields": {
                "command": str(Path(sys.executable).absolute()),
                "args": ["-I", "-B", str(ROOT / "scripts/field_stdio.py")],
                "env": parse_host(env),
            }
        }
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?")
    parser.add_argument("--fields", action="store_true")
    args = parser.parse_args()
    if args.fields == (args.root is not None):
        parser.error("supply a legacy root or --fields")
    result = field_config(dict(os.environ)) if args.fields else config(args.root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
