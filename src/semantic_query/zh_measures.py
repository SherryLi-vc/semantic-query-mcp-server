"""Conservative detection of explicit Chinese numeral-unit comparisons."""

__all__ = ["detected"]

_PREFIXES = tuple(sorted((
    "不少于", "不低于", "不小于", "不超过", "不大于", "不高于", "不多于",
    "超过", "超出", "大于", "高于", "多于", "至少", "最少", "不到",
    "不足", "小于", "低于", "少于", "至多", "最多", "等于",
), key=len, reverse=True))
_SUFFIXES = tuple(sorted((
    "以上", "以下", "以内", "之内", "以外", "之外", "之上", "之下", "内",
), key=len, reverse=True))
_UNITS = tuple(sorted((
    "毫秒", "微秒", "纳秒", "秒钟", "秒", "分钟", "分", "个小时",
    "小时", "个钟头", "钟头", "天", "日", "个星期", "星期", "周",
    "个月", "月", "年", "毫米", "厘米", "分米", "千米", "公里",
    "米", "里", "英寸", "英尺", "寸", "尺", "丈", "英里", "海里",
    "微米", "纳米", "毫克", "千克", "公斤", "克", "吨", "斤", "钱",
    "次", "件",
), key=len, reverse=True))
_DIGITS = "零〇一二两三四五六七八九壹贰叁肆伍陆柒捌玖"
_NUMBER_CHARS = frozenset(_DIGITS + "十百千万亿拾佰仟点半")
_NUMBER_START = (_NUMBER_CHARS - {"点"}) | {"负"}


def _skip_spaces(text, index):
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def _match(text, index, choices):
    for choice in choices:
        if text.startswith(choice, index):
            return index + len(choice)
    return None


def _number_end(text, index):
    """Return the last numeric character's end, leaving trailing space alone."""
    index = _skip_spaces(text, index)
    if index < len(text) and text[index] == "负":
        index = _skip_spaces(text, index + 1)
    if index >= len(text) or text[index] not in _NUMBER_START - {"负"}:
        return None
    last = None
    while index < len(text):
        char = text[index]
        if char in _NUMBER_CHARS:
            index += 1
            last = index
        elif char.isspace() and last is not None:
            index += 1
        else:
            break
    return last


def _unit_end(text, index):
    return _match(text, _skip_spaces(text, index), _UNITS)


def _has_suffix(text, index):
    return _match(text, _skip_spaces(text, index), _SUFFIXES) is not None


def _starts_range(text, first_end, unit_end, separators="到至"):
    index = _skip_spaces(text, unit_end or first_end)
    if index >= len(text) or text[index] not in separators:
        return False
    second_end = _number_end(text, index + 1)
    return second_end is not None and _unit_end(text, second_end) is not None


def _starts_between(text, index):
    first_end = _number_end(text, index + len("介于"))
    if first_end is None:
        return False
    unit_end = _unit_end(text, first_end)
    return _starts_range(text, first_end, unit_end, "到至和与")


def detected(text):
    """Return whether text contains a comparator/range and an explicit unit."""
    if type(text) is not str:
        raise ValueError("text must be a plain str")
    if len(text) > 4096:
        raise ValueError("text length exceeds 4096")

    index = 0
    while index < len(text):
        if text.startswith("介于", index) and _starts_between(text, index):
            return True
        prefix_end = _match(text, index, _PREFIXES)
        if prefix_end is not None:
            number_end = _number_end(text, prefix_end)
            if number_end is not None and _unit_end(text, number_end) is not None:
                return True
            index = prefix_end
            continue

        if text[index] in _NUMBER_START:
            number_end = _number_end(text, index)
            if number_end is not None:
                unit_end = _unit_end(text, number_end)
                if _starts_range(text, number_end, unit_end):
                    return True
                if unit_end is not None and _has_suffix(text, unit_end):
                    return True
                index = number_end
                continue
        index += 1
    return False
