"""Paged reading windows over unannotated spans."""

_MAX_COORD = 2**63 - 1
_MAX_WIDTH = 4096
_MAX_PAGE = 100


def _invalid():
    raise ValueError("invalid window_page argument")


def window_page(intervals, *, width, bounds):
    """Return (total, [(absolute_start, absolute_end), ...]) for a page.

    Each interval is cut independently from its start into consecutive
    half-open windows of exactly ``width`` positions, the final window of an
    interval possibly shorter. ``bounds(total)`` is called exactly once with
    the exact integer total window count and must return a plain tuple
    ``(first, stop)`` of zero-based window indexes selecting at most 100
    windows. Only the requested windows are materialized.
    """
    if type(intervals) is not list:
        _invalid()
    if type(width) is not int or width < 1 or width > _MAX_WIDTH:
        _invalid()
    if not callable(bounds):
        _invalid()

    previous_stop = -1
    for item in intervals:
        if type(item) is not tuple or len(item) != 2:
            _invalid()
        start, stop = item
        if type(start) is not int or type(stop) is not int:
            _invalid()
        if start < 0 or start >= stop or stop > _MAX_COORD:
            _invalid()
        if previous_stop >= 0 and start <= previous_stop:
            _invalid()
        previous_stop = stop

    counts = []
    total = 0
    for start, stop in intervals:
        count = -(-(stop - start) // width)
        counts.append(count)
        total += count

    result = bounds(total)
    if type(result) is not tuple or len(result) != 2:
        _invalid()
    first, last = result
    if type(first) is not int or type(last) is not int:
        _invalid()
    if total == 0:
        if first != 0 or last != 0:
            _invalid()
        return 0, []
    if first < 0 or first >= last or last > total or last - first > _MAX_PAGE:
        _invalid()

    windows = []
    skip = first
    remaining = last - first
    for (start, stop), count in zip(intervals, counts):
        if remaining == 0:
            break
        if skip >= count:
            skip -= count
            continue
        end_index = skip + remaining
        if end_index > count:
            end_index = count
        index = skip
        while index < end_index:
            window_start = start + index * width
            window_end = window_start + width
            if window_end > stop:
                window_end = stop
            windows.append((window_start, window_end))
            index += 1
        remaining -= end_index - skip
        skip = 0
    return total, windows
