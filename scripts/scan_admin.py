"""Read-only offline verification of saved scan pages inside the query image."""

import sys
from pathlib import Path


def main():
    if not (sys.flags.isolated and sys.dont_write_bytecode):
        raise ValueError
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.offline_guard import guard

    sys.addaudithook(guard)
    action = sys.argv.pop(1)
    if action == "audit":
        from scripts.audit_pages import main as audit

        return audit(pinned=True)
    if action == "complete":
        from scripts.complete_scan import main as complete

        return complete(pinned=True)
    raise ValueError


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit("Offline scan verification rejected")
