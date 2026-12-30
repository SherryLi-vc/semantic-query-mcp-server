"""Natural-language inference pair construction and verification (B20).

Pairs are built only from exact evidence quotes; judgement labels and reasons
never leak into premises.  Verification compares the primary judgement labels
against a strict JSON mapping supplied by a secondary model.
"""

import json

from .support import check_support, nli_status

_NLI_LABELS = frozenset({"entailment", "contradiction", "neutral"})
_IDENTITY_MAPPING = {
    "entailment": "entailment",
    "contradiction": "contradiction",
    "neutral": "neutral",
}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _check_definitions(definitions):
    _require(isinstance(definitions, dict) and definitions, "definitions must be a nonempty dict")
    for cid, text in definitions.items():
        _require(isinstance(cid, str) and cid.strip(), f"definition id {cid!r} must be a nonblank string")
        _require(isinstance(text, str) and text.strip(), f"definition {cid!r} must be a nonblank string")


def _indexed_judgments(judgments, definitions):
    """Validate coverage and return judgments keyed by constraint id."""
    _check_definitions(definitions)
    _require(isinstance(judgments, list), "judgments must be a list")
    by_id = {}
    for judgment in judgments:
        _require(isinstance(judgment, dict), "each judgment must be a dict")
        cid = judgment.get("constraint_id")
        _require(isinstance(cid, str) and cid.strip(), "judgment constraint_id must be a nonblank string")
        _require(cid in definitions, f"judgment {cid!r} is not in definitions")
        _require(cid not in by_id, f"duplicate judgment for {cid!r}")
        by_id[cid] = judgment
    missing = [cid for cid in definitions if cid not in by_id]
    _require(not missing, f"missing judgments for definitions: {missing}")
    return by_id


def _evidence_quotes(judgment, cid):
    evidence = judgment.get("evidence") or []
    _require(isinstance(evidence, list), f"evidence for {cid!r} must be a list")
    quotes = []
    for item in evidence:
        _require(isinstance(item, dict), f"evidence for {cid!r} must contain dicts")
        quote = item.get("quote")
        _require(isinstance(quote, str) and quote.strip(), f"evidence quote for {cid!r} must be a nonblank string")
        quotes.append(quote)
    return quotes


def _pairs_from(by_id, definitions):
    pairs = []
    for cid, hypothesis in definitions.items():
        quotes = _evidence_quotes(by_id[cid], cid)
        if quotes:
            pairs.append({"id": cid, "premise": "\n".join(quotes), "hypothesis": hypothesis})
    return pairs


def build_pairs(judgments, definitions):
    """Return ordered ``{id, premise, hypothesis}`` pairs for judgments with evidence."""
    return _pairs_from(_indexed_judgments(judgments, definitions), definitions)


def _parse_raw(raw, expected_ids):
    _require(isinstance(raw, str), "raw must be a JSON string")

    def _no_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            _require(key not in obj, f"duplicate key {key!r} in raw JSON")
            obj[key] = value
        return obj

    def _no_constants(name):
        raise ValueError(f"strict JSON does not allow {name}")

    try:
        data = json.loads(raw, object_pairs_hook=_no_duplicates, parse_constant=_no_constants)
    except ValueError as exc:
        raise ValueError(f"raw is not strict JSON: {exc}") from None
    _require(isinstance(data, dict), "raw must decode to a JSON object")
    keys = set(data)
    expected = set(expected_ids)
    missing = sorted(expected - keys)
    foreign = sorted(keys - expected)
    _require(not missing, f"raw is missing pairs: {missing}")
    _require(not foreign, f"raw contains foreign ids: {foreign}")
    for cid, label in data.items():
        _require(
            isinstance(label, str) and label in _NLI_LABELS,
            f"raw label for {cid!r} must be entailment, contradiction or neutral",
        )
    return data


def verify_pairs(judgments, definitions, raw, *, primary_model, secondary_model):
    """Compare primary judgement labels with a secondary model's strict JSON labels."""
    by_id = _indexed_judgments(judgments, definitions)
    pairs = _pairs_from(by_id, definitions)
    labels = _parse_raw(raw, [pair["id"] for pair in pairs])
    secondary = {cid: nli_status(label, _IDENTITY_MAPPING) for cid, label in labels.items()}
    if pairs:
        primary = {pair["id"]: by_id[pair["id"]].get("status") for pair in pairs}
        result = check_support(primary, secondary, primary_model=primary_model, secondary_model=secondary_model)
    else:
        result = {"status": "NOT_EVALUATED", "disagreements": []}
    pair_ids = {pair["id"] for pair in pairs}
    unchecked = sorted(cid for cid in definitions if cid not in pair_ids)
    status = result["status"]
    if status == "AGREEMENT" and unchecked:
        status = "PARTIAL"
    return {
        "status": status,
        "disagreements": result["disagreements"],
        "unchecked": unchecked,
        "secondary": secondary,
    }
