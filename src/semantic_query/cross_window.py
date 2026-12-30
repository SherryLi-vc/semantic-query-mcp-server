"""Count same-group peers around remainder log events."""

from bisect import bisect_left, bisect_right


def count_peers(events, window_seconds):
    """Return (prior, other remainder) peer counts keyed by remainder ID."""
    if type(window_seconds) is not int or not 1 <= window_seconds <= 3600:
        raise ValueError("invalid window")
    if type(events) is not list:
        raise ValueError("invalid events")

    groups = {}
    remainders = []
    record_ids = set()
    for event in events:
        if type(event) is not tuple or len(event) != 6:
            raise ValueError("invalid event")
        record_id, source, trace_id, request_id, instant_us, primary = event
        for text in event[:4]:
            if type(text) is not str or not text.strip():
                raise ValueError("invalid text")
            try:
                text.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError("invalid UTF-8 text") from None
        if (type(instant_us) is not int or type(primary) is not bool
                or record_id in record_ids):
            raise ValueError("invalid event")
        record_ids.add(record_id)
        key = (source, trace_id, request_id)
        groups.setdefault(key, []).append((instant_us, primary))
        if not primary:
            remainders.append((record_id, key, instant_us))

    indexes = {}
    for key, entries in groups.items():
        entries.sort(key=lambda entry: entry[0])
        timestamps = [entry[0] for entry in entries]
        prior_prefix = [0]
        for _, primary in entries:
            prior_prefix.append(prior_prefix[-1] + primary)
        indexes[key] = (timestamps, prior_prefix)

    radius_us = window_seconds * 1_000_000
    result = {}
    for record_id, key, instant_us in sorted(remainders):
        timestamps, prior_prefix = indexes[key]
        lower = bisect_left(timestamps, instant_us - radius_us)
        upper = bisect_right(timestamps, instant_us + radius_us)
        prior_count = prior_prefix[upper] - prior_prefix[lower]
        remainder_count = upper - lower - prior_count - 1
        result[record_id] = (prior_count, remainder_count)
    return result
