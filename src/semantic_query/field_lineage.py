"""Group field lineage evidence by predicate with strict validation."""

_REQUIRED_KEYS = (
    "predicate",
    "field",
    "record_id",
    "revision",
    "index_version",
    "source_id",
    "review",
)
_HEX_DIGITS = frozenset("0123456789abcdef")
_MANUAL = "manual"


def _text(value, message):
    if type(value) is not str:
        raise ValueError(message)
    if not value or value != value.strip():
        raise ValueError(message)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(message) from None
    return value


def _positive_int(value, message):
    if type(value) is not int or value <= 0:
        raise ValueError(message)
    return value


def _require_keys(entry, names, message):
    for name in names:
        if name not in entry:
            raise ValueError(message)


def group_proofs(evidence, *, rid, revision, version, dataset=None):
    """Group evidence indices by predicate after strict validation.

    Returns a fresh plain dict mapping each predicate to a list of
    zero-based indices into ``evidence``, in original order.
    Raises ValueError on any validation failure.
    """
    rid = _text(rid, "invalid rid")
    revision = _positive_int(revision, "invalid revision")
    version = _text(version, "invalid version")
    if dataset is not None:
        dataset = _text(dataset, "invalid dataset")

    if type(evidence) is not list:
        raise ValueError("invalid evidence")

    groups = {}
    consistency = {}
    source_id = None

    for index, entry in enumerate(evidence):
        if type(entry) is not dict:
            raise ValueError("invalid evidence entry")
        for key in entry:
            _text(key, "invalid evidence key")
        _require_keys(entry, _REQUIRED_KEYS, "missing evidence key")

        predicate = _text(entry["predicate"], "invalid predicate")
        field = _text(entry["field"], "invalid field")
        record_id = _text(entry["record_id"], "invalid record_id")
        entry_revision = _positive_int(entry["revision"], "invalid revision")
        index_version = _text(entry["index_version"], "invalid index_version")
        entry_source = _text(entry["source_id"], "invalid source_id")
        review = _text(entry["review"], "invalid review")

        if record_id != rid:
            raise ValueError("record_id mismatch")
        if entry_revision != revision:
            raise ValueError("revision mismatch")
        if index_version != version:
            raise ValueError("index_version mismatch")
        if source_id is None:
            source_id = entry_source
        elif entry_source != source_id:
            raise ValueError("source_id mismatch")
        if dataset is not None and entry_source != dataset:
            raise ValueError("source_id mismatch")

        if review == "APPROVED":
            _require_keys(entry, ("review_revision", "model"), "missing review fields")
            review_revision = _positive_int(
                entry["review_revision"], "invalid review_revision"
            )
            if review_revision != revision:
                raise ValueError("review_revision mismatch")
            model = _text(entry["model"], "invalid model")
            if model != _MANUAL:
                raise ValueError("invalid model")
            provenance = ()
        elif review == "MODEL_ONLY":
            _require_keys(entry, ("model", "prompt"), "missing review fields")
            provenance = (
                _text(entry["model"], "invalid model"),
                _text(entry["prompt"], "invalid prompt"),
            )
        elif review == "OFFLINE_REVIEW":
            _require_keys(
                entry, ("reviewer", "review_sha256"), "missing review fields"
            )
            reviewer = _text(entry["reviewer"], "invalid reviewer")
            review_sha256 = _text(entry["review_sha256"], "invalid review_sha256")
            if len(review_sha256) != 64 or any(
                char not in _HEX_DIGITS for char in review_sha256
            ):
                raise ValueError("invalid review_sha256")
            provenance = (reviewer, review_sha256)
        elif review == "PENDING":
            provenance = ()
        else:
            raise ValueError("invalid review")

        signature = (field, review, provenance)
        if predicate in consistency:
            if consistency[predicate] != signature:
                raise ValueError("inconsistent evidence")
            groups[predicate].append(index)
        else:
            consistency[predicate] = signature
            groups[predicate] = [index]

    return groups
