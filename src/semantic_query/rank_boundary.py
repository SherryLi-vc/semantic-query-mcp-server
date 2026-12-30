"""Validate a ranked candidate list and summarize its selection boundary."""

import math


def _invalid():
    raise ValueError("invalid input")


def rank_boundary(rows, *, limit):
    """Return selection counts for sorted rows without modifying them."""
    if type(rows) is not list or not rows:
        _invalid()
    if type(limit) is not int or limit <= 0:
        _invalid()

    seen_ids = set()
    eligible = 0
    selected = 0
    have_previous = False
    previous_score = None
    previous_id = None
    group_selected = 0
    boundary_score = None
    tied_in = 0
    tied_out = 0

    for row in rows:
        if type(row) is not dict:
            _invalid()
        try:
            identifier = row["id"]
            score = row["score"]
            candidate = row["candidate"]
        except KeyError:
            _invalid()

        if type(identifier) is not str:
            _invalid()
        if not identifier or identifier != identifier.strip():
            _invalid()
        if any("\ud800" <= character <= "\udfff" for character in identifier):
            _invalid()
        if identifier in seen_ids:
            _invalid()
        seen_ids.add(identifier)

        if type(score) not in (int, float):
            _invalid()
        if type(score) is float and not math.isfinite(score):
            _invalid()
        if score < 0:
            _invalid()
        if type(candidate) is not bool:
            _invalid()

        same_score = have_previous and score == previous_score
        if have_previous:
            if score > previous_score:
                _invalid()
            if same_score and identifier < previous_id:
                _invalid()
        if not same_score:
            group_selected = 0

        positive = score > 0
        if positive:
            eligible += 1
        should_select = positive and eligible <= limit
        if candidate is not should_select:
            _invalid()

        if should_select:
            selected += 1
            group_selected += 1

        if should_select and eligible == limit:
            boundary_score = score
            tied_in = group_selected
            tied_out = 0
        elif boundary_score is not None and score == boundary_score:
            tied_out += 1

        previous_score = score
        previous_id = identifier
        have_previous = True

    if selected == eligible or tied_out == 0:
        tied_in = 0
        tied_out = 0

    return {
        "eligible": eligible,
        "selected": selected,
        "tied_in": tied_in,
        "tied_out": tied_out,
    }
