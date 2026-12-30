_ERROR_MESSAGE = "invalid source window"


class SourceWindow:
    __slots__ = ("_active", "_expected", "_page_size", "_pages", "_position")

    def __init__(self, expected, *, page_size):
        if type(expected) is not list:
            raise ValueError(_ERROR_MESSAGE)
        if type(page_size) is not int or not 1 <= page_size <= 4096:
            raise ValueError(_ERROR_MESSAGE)

        snapshot = tuple(expected)
        seen = set()
        for value in snapshot:
            if type(value) is not str or not value or value.strip() != value:
                raise ValueError(_ERROR_MESSAGE)
            if any(0xD800 <= ord(character) <= 0xDFFF for character in value):
                raise ValueError(_ERROR_MESSAGE)
            if value in seen:
                raise ValueError(_ERROR_MESSAGE)
            seen.add(value)

        self._expected = snapshot
        self._page_size = page_size
        self._position = 0
        self._pages = 0
        self._active = True

    def accept(self, keys):
        if not self._active:
            raise ValueError(_ERROR_MESSAGE)
        self._active = False

        remaining = len(self._expected) - self._position
        required = min(self._page_size, remaining)
        if required == 0 or type(keys) is not list or len(keys) != required:
            raise ValueError(_ERROR_MESSAGE)

        for offset, key in enumerate(keys):
            if type(key) is not str or key != self._expected[self._position + offset]:
                raise ValueError(_ERROR_MESSAGE)

        self._position += required
        self._pages += 1
        self._active = True
        return None

    def finish(self):
        if not self._active:
            raise ValueError(_ERROR_MESSAGE)
        self._active = False

        if self._position != len(self._expected):
            raise ValueError(_ERROR_MESSAGE)

        return {
            "count": len(self._expected),
            "pages": self._pages,
            "first": self._expected[0] if self._expected else None,
            "last": self._expected[-1] if self._expected else None,
        }
