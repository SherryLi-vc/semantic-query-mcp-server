"""Strict, side-effect-free validation of semantic-query asset manifests."""

import json


_ERROR = "invalid asset manifest"
_TOP_FIELDS = {"dense", "sparse"}
_MODEL_FIELDS = {"repo", "commit", "license", "files"}
_FILE_FIELDS = {"rfilename", "blobId", "sha256", "size"}
_LFS_FIELDS = {"sha256", "size", "pointerSize"}
_DENSE_REPO = "Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q"
_DENSE_FILES = {
    "config.json",
    "model_optimized.onnx",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
}
_SPARSE_FILES = {"config.json", "english.txt"}
_LFS_FILES = {"model_optimized.onnx", "tokenizer.json"}
_HEX = frozenset("0123456789abcdef")


def _object_from_pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(_ERROR)
        value[key] = item
    return value


def _reject_constant(_constant):
    raise ValueError(_ERROR)


def _require(condition):
    if not condition:
        raise ValueError(_ERROR)


def _is_exact_dict(value, fields):
    return type(value) is dict and set(value) == fields


def _is_lower_hex(value, length):
    return (
        type(value) is str
        and len(value) == length
        and all(character in _HEX for character in value)
    )


def _is_size(value):
    return type(value) is int and 0 < value <= 536870912


def _validate_file(name, value):
    lfs_required = name in _LFS_FILES
    expected_fields = _FILE_FIELDS | ({"lfs"} if lfs_required else set())
    _require(_is_exact_dict(value, expected_fields))
    _require(value["rfilename"] == name)
    _require(_is_lower_hex(value["blobId"], 40))
    _require(_is_lower_hex(value["sha256"], 64))
    _require(_is_size(value["size"]))
    if lfs_required:
        lfs = value["lfs"]
        _require(_is_exact_dict(lfs, _LFS_FIELDS))
        _require(type(lfs["sha256"]) is str and lfs["sha256"] == value["sha256"])
        _require(type(lfs["size"]) is int and lfs["size"] == value["size"])
        _require(type(lfs["pointerSize"]) is int)
        _require(1 <= lfs["pointerSize"] <= 4096)


def _validate_model(value, repo, file_names):
    _require(_is_exact_dict(value, _MODEL_FIELDS))
    _require(value["repo"] == repo)
    _require(_is_lower_hex(value["commit"], 40))
    _require(value["license"] == "apache-2.0")
    files = value["files"]
    _require(_is_exact_dict(files, file_names))
    for name, file_value in files.items():
        _validate_file(name, file_value)


def parse_manifest(raw: bytes) -> dict:
    """Parse and validate a manifest, raising a non-echoing ValueError on failure."""
    try:
        _require(isinstance(raw, bytes))
        text = raw.decode("utf-8", errors="strict")
        value = json.loads(
            text,
            object_pairs_hook=_object_from_pairs,
            parse_constant=_reject_constant,
        )
        _require(_is_exact_dict(value, _TOP_FIELDS))
        _validate_model(value["dense"], _DENSE_REPO, _DENSE_FILES)
        _validate_model(value["sparse"], "Qdrant/bm25", _SPARSE_FILES)
        return value
    except (ValueError, TypeError, RecursionError):
        raise ValueError(_ERROR) from None
