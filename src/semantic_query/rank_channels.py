"""Validation of ranked channel layouts.

A layout pairs every channel ``[predicate_id, lane]`` with a group of
channel positions.  Channels form one contiguous block per predicate, in
predicate order, with lanes ``lexical``, ``term`` (zero or more),
``attribute`` and ``embed`` exactly in that order.  Positions in non-embed
groups must be strictly increasing; the union of a predicate's non-embed
positions must be a subset of its embed group.
"""

import re

_MAX_PREDICATES = 32
_LANE_LEXICAL = "lexical"
_LANE_TERM = "term"
_LANE_ATTRIBUTE = "attribute"
_LANE_EMBED = "embed"
_ID_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")


def _fail():
    raise ValueError("invalid rank channels")


def _is_predicate_id(value):
    return type(value) is str and _ID_PATTERN.fullmatch(value) is not None


def _is_channel(channel, predicate_id, lane):
    return (
        type(channel) is list
        and len(channel) == 2
        and type(channel[0]) is str
        and channel[0] == predicate_id
        and type(channel[1]) is str
        and channel[1] == lane
    )


def _group_positions(group, increasing):
    """Collect positions of one group; positions index records, not channels."""
    if type(group) is not list:
        _fail()
    positions = set()
    previous = -1
    for position in group:
        if type(position) is not int or position < 0:
            _fail()
        if position in positions:
            _fail()
        if increasing and position <= previous:
            _fail()
        positions.add(position)
        previous = position
    return positions


def _take_channel(channels, groups, index, predicate_id, lane, non_embed):
    if not _is_channel(channels[index], predicate_id, lane):
        _fail()
    non_embed.update(_group_positions(groups[index], True))
    return index + 1


def validate_channels(predicates, channels, groups):
    """Validate a channel layout.

    ``predicates`` is a nonempty ordered list of at most 32 unique predicate
    ids.  ``channels`` is a list of ``[predicate_id, lane]`` pairs and
    ``groups`` is a parallel list of position lists.  Raises ``ValueError``
    for any invalid input and returns ``None`` on success.  Pure function:
    no mutation, no IO.
    """
    if type(predicates) is not list or not 1 <= len(predicates) <= _MAX_PREDICATES:
        _fail()
    seen = set()
    for predicate_id in predicates:
        if not _is_predicate_id(predicate_id) or predicate_id in seen:
            _fail()
        seen.add(predicate_id)
    if type(channels) is not list or type(groups) is not list:
        _fail()
    channel_count = len(channels)
    if len(groups) != channel_count:
        _fail()
    index = 0
    for predicate_id in predicates:
        if index >= channel_count:
            _fail()
        non_embed = set()
        index = _take_channel(channels, groups, index, predicate_id, _LANE_LEXICAL, non_embed)
        while (
            index < channel_count
            and _is_channel(channels[index], predicate_id, _LANE_TERM)
        ):
            index = _take_channel(
                channels, groups, index, predicate_id, _LANE_TERM, non_embed
            )
        if index >= channel_count or not _is_channel(
            channels[index], predicate_id, _LANE_ATTRIBUTE
        ):
            _fail()
        index = _take_channel(
            channels, groups, index, predicate_id, _LANE_ATTRIBUTE, non_embed
        )
        if index >= channel_count or not _is_channel(
            channels[index], predicate_id, _LANE_EMBED
        ):
            _fail()
        embed_positions = _group_positions(groups[index], False)
        if not non_embed <= embed_positions:
            _fail()
        index += 1
    if index != channel_count:
        _fail()
    return None
