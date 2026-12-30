"""Convert between ranked identifiers and their positions in a scope."""


def _invalid():
    raise ValueError("invalid input") from None


def _make_scope_index(scope):
    if type(scope) is not list or not scope:
        _invalid()

    index = {}
    previous = None
    for offset, identifier in enumerate(scope):
        if (
            type(identifier) is not str
            or not identifier
            or identifier != identifier.strip()
        ):
            _invalid()
        try:
            identifier.encode("utf-8")
        except UnicodeError:
            _invalid()
        if previous is not None and not previous < identifier:
            _invalid()
        index[identifier] = offset
        previous = identifier
    return index


def encode_positions(scope, groups):
    """Encode ranked groups as zero-based offsets into *scope*."""
    scope_index = _make_scope_index(scope)
    if type(groups) is not list or not groups:
        _invalid()

    result = []
    for group in groups:
        if type(group) is not list:
            _invalid()
        encoded_group = []
        seen = set()
        for identifier in group:
            if type(identifier) is not str:
                _invalid()
            try:
                offset = scope_index[identifier]
            except KeyError:
                _invalid()
            if offset in seen:
                _invalid()
            seen.add(offset)
            encoded_group.append(offset)
        result.append(encoded_group)
    return result


def decode_positions(scope, offsets):
    """Decode zero-based scope offsets into ranked identifier groups."""
    identifiers = _make_scope_index(scope)
    scope_size = len(identifiers)
    if type(offsets) is not list or not offsets:
        _invalid()

    result = []
    for group in offsets:
        if type(group) is not list:
            _invalid()
        decoded_group = []
        seen = set()
        for offset in group:
            if type(offset) is not int or not 0 <= offset < scope_size:
                _invalid()
            if offset in seen:
                _invalid()
            seen.add(offset)
            decoded_group.append(scope[offset])
        result.append(decoded_group)
    return result
