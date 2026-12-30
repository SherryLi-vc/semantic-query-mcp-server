"""Explicit opt-in download of only the pinned public model assets for local tests."""

from pathlib import Path
import argparse, hashlib, subprocess, tempfile, sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.semantic_query.asset_manifest import parse_manifest


def validate(path, meta):
    content = path.read_bytes()
    if len(content) != meta["size"]:
        raise ValueError("size mismatch")
    if meta.get("lfs"):
        if hashlib.sha256(content).hexdigest() != meta["lfs"]["sha256"]:
            raise ValueError("asset hash mismatch")
    elif (
        hashlib.sha1(
            b"blob " + str(len(content)).encode() + b"\0" + content
        ).hexdigest()
        != meta["blobId"]
    ):
        raise ValueError("git blob mismatch")
    digest = hashlib.sha256(content).hexdigest()
    if digest != meta["sha256"]:
        raise ValueError("SHA-256 mismatch")
    return digest


def fetch(root, raw):
    manifest = parse_manifest(raw)
    if root.is_symlink() or (
        root.exists()
        and (not root.is_dir() or {p.name for p in root.iterdir()} - set(manifest))
    ):
        raise ValueError("unexpected root")
    for kind, entry in manifest.items():
        folder = root / kind
        if folder.is_symlink():
            raise ValueError("unexpected asset link")
        folder.mkdir(parents=True, exist_ok=True)
        if {p.name for p in folder.iterdir()} - set(entry["files"]):
            raise ValueError("unknown assets")
        for filename, asset in entry["files"].items():
            dest = folder / filename
            if dest.is_symlink() or (
                dest.exists() and (not dest.is_file() or dest.stat().st_nlink != 1)
            ):
                raise ValueError("unexpected asset type")
            if not dest.exists():
                url = f"https://huggingface.co/{entry['repo']}/resolve/{entry['commit']}/{filename}"
                with tempfile.TemporaryDirectory(dir=folder) as tmp:
                    temp = Path(tmp) / "download"
                    subprocess.run(
                        [
                            "curl",
                            "--proto",
                            "=https",
                            "--proto-redir",
                            "=https",
                            "--fail",
                            "-sSL",
                            "--max-time",
                            "240",
                            "--retry",
                            "2",
                            "-o",
                            str(temp),
                            url,
                        ],
                        check=True,
                    )
                    validate(temp, asset)
                    temp.rename(dest)
            print(kind, filename, validate(dest, asset), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    fetch(
        args.root,
        Path(__file__).with_name("retrieval-assets.json").read_bytes(),
    )
