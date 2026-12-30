"""Count capped dictionary phrase matches inside one extraction window."""

__all__ = ["rule_pressure"]

_CAP = 257
_ERROR = "invalid input"


def rule_pressure(window, phrases, overlap):
    """Return the number of ``phrases`` occurrences in ``window``, capped at 257.

    Matching is literal via :meth:`str.find`.  Each phrase is searched
    independently; with ``overlap`` false the search resumes after the end of
    the match, otherwise one character past its start.  Counting stops as soon
    as the cap is reached, but every input is validated (including a
    rejection of lone surrogate code points) before any counting.
    """
    if type(window) is not str:
        raise ValueError(_ERROR)
    if type(phrases) is not list:
        raise ValueError(_ERROR)
    if type(overlap) is not bool:
        raise ValueError(_ERROR)
    for phrase in phrases:
        if type(phrase) is not str or not phrase.strip():
            raise ValueError(_ERROR)
    try:
        window.encode("utf-8")
        for phrase in phrases:
            phrase.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(_ERROR) from None

    count = 0
    for phrase in phrases:
        step = 1 if overlap else len(phrase)
        position = window.find(phrase)
        while position != -1:
            count += 1
            if count >= _CAP:
                return _CAP
            position = window.find(phrase, position + step)
    return count
