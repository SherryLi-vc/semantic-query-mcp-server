"""Offline field-index backup and guarded recovery into a new private directory."""
import argparse
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        sys.exit("use -I -B")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.offline_guard import guard
    sys.addaudithook(guard)
    import socket
    socket.has_ipv6 = False
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", SQ_QDRANT_MODE="memory")

from scripts.sq import configured
from src.semantic_query.dataset_profile import check, decode
from src.semantic_query.field_store import Store
from src.semantic_query.index_archive import validate_receipt
from src.semantic_query.restore_heads import restore_plan
from src.semantic_query.scope_proof import digest
from src.semantic_query.sources.snapshot import SnapshotRoot, snapshot_bytes
from src.semantic_query.state_binding import private_file


def heads(db):
    rows = {}
    for rid, rev, stamp, blocked in db.execute("SELECT id,rev,hash,blocked FROM heads"):
        check(type(blocked) is int and blocked in (0, 1) and rid not in rows)
        rows[rid] = (rev, stamp, bool(blocked))
    return rows


def current(store, expected):
    _, snap, rows, _ = store.current()
    check(snap == expected)
    store._audit_scope(rows)
    return heads(store.db)


def verified(store, snap):
    version = store.p.index_version
    row = store.db.execute("SELECT * FROM versions WHERE v=?", (version,)).fetchone()
    check(row and row["verified"] == row["snap"] == snap and
          decode(row["config"]) == store.p.model_dump() and
          store.meta("active") == version and store.completed_job(snap))


def integrity(db):
    check([tuple(r) for r in db.execute("PRAGMA integrity_check")] == [("ok",)])


def identity(path, store):
    check(private_file(path.lstat()))
    with path.open("rb") as data:
        stamp = hashlib.file_digest(data, "sha256").hexdigest()
    return dict(database_sha256=stamp, size=path.stat().st_size,
                profile=digest(store.p.model_dump()), scope=store.scope)


def backup(store, tmp, snap, authority):
    verified(store, snap)
    path = tmp / "index.backup"
    path.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(path)) as copy:
        store.db.backup(copy)
        integrity(copy)
        check(heads(copy) == authority)
    facts = identity(path, store)
    receipt = dict(format="sq-index-backup-v1", snapshot=snap, heads=digest(authority), **facts)
    validate_receipt(receipt, **facts)
    raw = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
    with (tmp / "receipt.json").open("xb") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(raw)
    return dict(receipt_sha256=hashlib.sha256(raw).hexdigest(), size=facts["size"])


def restore(store, tmp, snap, authority, archive, pin, recall):
    raw = snapshot_bytes(archive, "receipt.json", max_bytes=4096)
    check(hashlib.sha256(raw).hexdigest() == pin)
    receipt = decode(raw)
    source = archive / "index.backup"
    path = tmp / "scans.sqlite"
    info = source.lstat()
    check(private_file(info))
    validate_receipt(receipt, scope=store.scope, profile=digest(store.p.model_dump()),
                     database_sha256=receipt["database_sha256"], size=info.st_size)
    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW), "rb") as data, path.open("xb") as out:
        os.fchmod(out.fileno(), 0o600)
        check(os.path.samestat(info, os.fstat(data.fileno())))
        remaining = info.st_size
        while remaining:
            block = data.read(min(2**20, remaining))
            check(block)
            out.write(block)
            remaining -= len(block)
        check(not data.read(1))
    # Do not give SQLite any bytes until both the external and file pins match.
    validate_receipt(receipt, **identity(path, store))
    with closing(Store(store.root, tmp, store.p, store.principal, assets=store.assets)) as target:
        db = target.db
        integrity(db)
        verified(target, receipt["snapshot"])
        prior = heads(db)
        check(digest(prior) == receipt["heads"])
        stale = restore_plan(prior, authority)
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM meta WHERE k='active'")
            db.execute("UPDATE versions SET verified=NULL")
            target.purge(stale)
            db.execute("DELETE FROM verdicts")
            db.execute("DELETE FROM edits")
            db.executemany("INSERT OR REPLACE INTO heads VALUES(?,?,?,?)",
                           ((k, *v) for k, v in authority.items()))
            target.bump()
        result = target.run(expected=snap)
        check(result["status"] == "SUCCESS")
        with db:
            db.executemany("INSERT INTO edits(id,field,revision,hash,items) VALUES(?,?,?,?,?)",
                           store.db.execute("SELECT id,field,revision,hash,items FROM edits"))
        check(target.verify(True, recall=recall, all_vectors=True)["snapshot"] == snap)
        check(current(target, snap) == authority)
        integrity(db)
        return dict(purged=len(stale), computed=result["computed"], reused=result["reused"],
                    blocked=sum(b for _, _, b in authority.values()))


def private(path):
    check(path.is_absolute() and path.resolve(strict=True) == path and path.is_dir())
    info = path.stat()
    check(info.st_uid == os.getuid() and not info.st_mode & 0o077)


def publish(parent, tmp, name):
    """Atomic publication relative to the locked parent, never replacing a late arrival."""
    import ctypes

    if sys.platform == "darwin":
        symbol, flag = "renameatx_np", 4  # RENAME_EXCL
    elif sys.platform == "linux":
        symbol, flag = "renameat2", 1  # RENAME_NOREPLACE
    else:
        raise ValueError("exclusive directory rename unavailable")
    rename = getattr(ctypes.CDLL(None, use_errno=True), symbol, None)
    check(rename is not None)
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    parent.verify()
    src = os.fsencode(tmp.relative_to(parent.path))
    if rename(parent._fd, src, parent._fd, os.fsencode(name), flag):
        raise OSError(ctypes.get_errno(), "exclusive publication failed")


def recover(store, output, *, snapshot, archive=None, pin=None, recall=None):
    """Never write the live ledger or switch an Agent to the recovery directory."""
    check(store.readonly and not store.db.in_transaction and output.name not in ("", ".."))
    check((archive is None) == (pin is None))
    private(output.parent)
    paths = [store.root, store.file.folder, output]
    if archive is not None:
        private(archive)
        check(set(os.listdir(archive)) == {"index.backup", "receipt.json"})
        paths.append(archive)
    for i, a in enumerate(paths):
        for b in paths[:i]:
            check(not a.is_relative_to(b) and not b.is_relative_to(a))
    with closing(SnapshotRoot(output.parent)) as parent:
        fcntl.flock(parent._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(not os.path.lexists(output))
        with TemporaryDirectory(dir=output.parent) as scratch:
            tmp = Path(scratch) / "candidate"
            tmp.mkdir(mode=0o700)
            with store._directory_lock(fcntl.LOCK_SH):
                initial = store._generation(), store.db.total_changes
                authority = current(store, snapshot)
                if archive is None:
                    report = backup(store, tmp, snapshot, authority)
                else:
                    report = restore(store, tmp, snapshot, authority, archive, pin, recall)
                # Keep the ledger lock through publication. A short final read
                # transaction also catches out-of-band commits during staging.
                with store.db:
                    store.db.execute("BEGIN")
                    check(current(store, snapshot) == authority)
                    check(initial == (store._generation(), store.db.total_changes))
                    private(output.parent)
                    publish(parent, tmp, output.name)
    return dict(**report, snapshot=snapshot, activated=False, release_authorized=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("backup", "restore"))
    parser.add_argument("--profile", required=True)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--pin")
    args = parser.parse_args()
    try:
        check((args.action == "restore") == (args.archive is not None))
        for name in ("SQ_PROFILES", "SQ_FIELD_ASSETS"):
            if os.environ.get(name):
                root = Path(os.environ[name]).resolve(strict=True)
                for path in (args.output, args.archive):
                    if path is not None:
                        check(not path.is_relative_to(root) and not root.is_relative_to(path))
        with closing(configured(args.profile, readonly=True)) as store:
            recall = None
            if args.archive and store.p.recall_sha256:
                recall = snapshot_bytes(Path(os.environ["SQ_PROFILES"]), args.profile + ".recall.json")
            report = recover(store, args.output, snapshot=args.snapshot, archive=args.archive,
                             pin=args.pin, recall=recall)
        print(json.dumps(report, sort_keys=True))
    except Exception:
        sys.exit("Index operation blocked")


if __name__ == "__main__":
    main()
