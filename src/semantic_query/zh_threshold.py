"""Detect explicit numeric thresholds in normalized Chinese text."""

_MAX_LENGTH = 4096
_UNITS = tuple(sorted(
    (
        "mg", "g", "kg", "mm", "cm", "m", "ms", "s", "min", "h", "%",
        "毫克", "克", "千克", "公斤", "毫米", "厘米", "米", "毫秒", "秒",
        "分钟", "小时", "次", "个", "件", "元", "分", "年", "月", "日",
    ),
    key=len,
    reverse=True,
))
_COMPARATORS = (
    "及以上", "及以下", "或以上", "或以下", "以上", "以下", "以内", "以外",
    "之内", "之外", "之前", "之后", "以前", "以后",
)


def _skip_spaces(text, index):
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def _number_end(text, start):
    """Return the end of an ASCII signed decimal, or start if absent."""
    index = start
    if index < len(text) and text[index] in "+-":
        index += 1
    integer_start = index
    while index < len(text) and "0" <= text[index] <= "9":
        index += 1
    has_digits = index > integer_start
    if index < len(text) and text[index] == ".":
        fraction_start = index + 1
        index = fraction_start
        while index < len(text) and "0" <= text[index] <= "9":
            index += 1
        if index > fraction_start:
            has_digits = True
        elif has_digits:
            index = fraction_start - 1
        else:
            return start
    return index if has_digits else start


def _unit_end(text, index):
    for unit in _UNITS:
        if text.startswith(unit, index):
            return index + len(unit)
    return index


def _is_threshold(text, index):
    index = _skip_spaces(text, index)
    unit_end = _unit_end(text, index)
    index = _skip_spaces(text, unit_end)
    return any(text.startswith(word, index) for word in _COMPARATORS)


def _has_jianyu_before(text, start):
    index = start - 1
    while index >= 0 and text[index].isspace():
        index -= 1
    return index >= 1 and text[index - 1:index + 1] == "介于"


def _is_range(text, start, end):
    index = _skip_spaces(text, end)
    index = _skip_spaces(text, _unit_end(text, index))
    for separator in ("到", "至", "~"):
        if text.startswith(separator, index):
            second = _skip_spaces(text, index + 1)
            second_end = _number_end(text, second)
            if second_end == second:
                return False
            after_second = _skip_spaces(text, second_end)
            return _unit_end(text, after_second) != after_second
    if (
        _has_jianyu_before(text, start)
        and index < len(text)
        and text[index] in "和与"
    ):
        second = _skip_spaces(text, index + 1)
        return _number_end(text, second) != second
    return False


def detected(text: str) -> bool:
    """Return whether text contains a supported numeric comparison or range."""
    if type(text) is not str or len(text) > _MAX_LENGTH:
        raise ValueError("text must be a plain str of at most 4096 characters")
    normalized = text.casefold()
    index = 0
    while index < len(normalized):
        end = _number_end(normalized, index)
        if end == index:
            index += 1
            continue
        if _is_threshold(normalized, end) or _is_range(normalized, index, end):
            return True
        index = end
    return False
