"""Export projection of a row together with a deep copy of its original record.

``project_row`` validates the trusted inputs it receives, then returns a deep,
fully independent copy of ``item`` extended with an ``original`` property that
is a deep copy of ``original``. When temporal information is supplied the
``replaces`` column of the copied original is overwritten with the precomputed
link target (or ``None`` to redact a hidden value). Inputs are never mutated.
"""

import copy

__all__ = ["project_row"]

_MAX_REVISION = 10**18 - 1

_MSG_ITEM = "invalid item"
_MSG_ORIGINAL = "invalid original"
_MSG_COLUMN = "invalid column name"
_MSG_SOURCE = "source columns do not match item"
_MSG_REPLACES = "invalid replaces column"
_MSG_LINKS = "invalid links mapping"
_MSG_LINK = "invalid link entry"


def _is_text(value):
    """Exact plain, trimmed, non-blank, UTF-8 encodable string."""
    if type(value) is not str:
        return False
    if value == "" or value.strip() != value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _has_plain_text_keys(mapping):
    for name in mapping:
        if type(name) is not str:
            return False
        try:
            name.encode("utf-8")
        except UnicodeEncodeError:
            return False
    return True


def _is_plain_mapping(value):
    return type(value) is dict and _has_plain_text_keys(value)


def _is_exact_revision(value):
    return type(value) is int and 1 <= value <= _MAX_REVISION


def project_row(item, original, *, key, revision, replaces=None, links=None):
    """Return a deep independent copy of ``item`` with an ``original`` property.

    ``key`` and ``revision`` name the columns of ``original`` holding the
    item's id and revision. ``replaces``/``links`` (both or neither) describe
    the temporal projection: ``links[item['id']]`` replaces
    ``original[replaces]`` in the copied original.
    """
    if not _is_plain_mapping(item):
        raise ValueError(_MSG_ITEM)
    if not _is_plain_mapping(original):
        raise ValueError(_MSG_ORIGINAL)

    # --- item -----------------------------------------------------------
    if "original" in item:
        raise ValueError(_MSG_ITEM)
    if "id" not in item or not _is_text(item["id"]):
        raise ValueError(_MSG_ITEM)
    item_id = item["id"]
    if "revision" not in item or not _is_exact_revision(item["revision"]):
        raise ValueError(_MSG_ITEM)
    item_revision = item["revision"]

    # --- column names ---------------------------------------------------
    if not _is_text(key) or not _is_text(revision) or key == revision:
        raise ValueError(_MSG_COLUMN)

    # --- source agreement ----------------------------------------------
    if key not in original or revision not in original:
        raise ValueError(_MSG_SOURCE)
    if type(original[key]) is not str or original[key] != item_id:
        raise ValueError(_MSG_SOURCE)
    if not _is_exact_revision(original[revision]) or original[revision] != item_revision:
        raise ValueError(_MSG_SOURCE)

    # --- temporal projection -------------------------------------------
    temporal = replaces is not None or links is not None
    target = None
    if temporal:
        if not _is_text(replaces) or replaces == key or replaces == revision:
            raise ValueError(_MSG_REPLACES)
        if type(links) is not dict:
            raise ValueError(_MSG_LINKS)
        if replaces not in original:
            raise ValueError(_MSG_REPLACES)
        if item_id not in links:
            raise ValueError(_MSG_LINK)
        target = links[item_id]
        if target is not None:
            if not _is_text(target):
                raise ValueError(_MSG_LINK)
            if target == item_id:
                raise ValueError(_MSG_LINK)
            if type(original[replaces]) is not str or original[replaces] != target:
                raise ValueError(_MSG_LINK)
            if target not in links:
                raise ValueError(_MSG_LINK)

    # --- projection (inputs untouched) ---------------------------------
    projected = copy.deepcopy(item)
    projected_original = copy.deepcopy(original)
    if temporal:
        projected_original[replaces] = target
    projected["original"] = projected_original
    return projected
