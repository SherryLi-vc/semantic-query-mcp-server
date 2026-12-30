import re


_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")
_REQUIRED_PLAN_KEYS = {"predicates", "expression"}
_REQUIRED_PREDICATE_KEYS = {"id", "field", "text"}
_ALLOWED_PREDICATE_KEYS = _REQUIRED_PREDICATE_KEYS | {"name", "value", "subject"}
_BRANCH_OPERATORS = {"and", "or"}
_SINGLE_OPERATORS = {"not", "exclude_present"}


def _reject():
    raise ValueError


def _has_unpaired_surrogate(value):
    index = 0
    while index < len(value):
        codepoint = ord(value[index])
        if 0xD800 <= codepoint <= 0xDBFF:
            if index + 1 >= len(value):
                return True
            following = ord(value[index + 1])
            if not 0xDC00 <= following <= 0xDFFF:
                return True
            index += 2
            continue
        if 0xDC00 <= codepoint <= 0xDFFF:
            return True
        index += 1
    return False


def _check_dictionary(value):
    if type(value) is not dict:
        _reject()
    for key in value:
        if type(key) is not str or _has_unpaired_surrogate(key):
            _reject()


def _check_nonblank(value, maximum=None):
    if type(value) is not str or _has_unpaired_surrogate(value):
        _reject()
    if not value.strip():
        _reject()
    if maximum is not None and len(value) > maximum:
        _reject()


def _check_trimmed(value, maximum):
    _check_nonblank(value, maximum)
    if value != value.strip():
        _reject()


def _check_fields(fields):
    _check_dictionary(fields)
    if not fields:
        _reject()
    for field, attributes in fields.items():
        _check_nonblank(field)
        if type(attributes) is not list:
            _reject()
        seen = set()
        for attribute in attributes:
            _check_nonblank(attribute)
            if attribute in seen:
                _reject()
            seen.add(attribute)


def _check_predicates(predicates, fields):
    if type(predicates) is not list or not 1 <= len(predicates) <= 32:
        _reject()
    identifiers = set()
    for predicate in predicates:
        _check_dictionary(predicate)
        keys = set(predicate)
        if not _REQUIRED_PREDICATE_KEYS <= keys or not keys <= _ALLOWED_PREDICATE_KEYS:
            _reject()

        identifier = predicate["id"]
        if type(identifier) is not str or _IDENTIFIER.fullmatch(identifier) is None:
            _reject()
        if identifier in identifiers:
            _reject()
        identifiers.add(identifier)

        field = predicate["field"]
        if type(field) is not str or field not in fields:
            _reject()
        _check_trimmed(predicate["text"], 1024)

        has_name = "name" in predicate
        if has_name != ("value" in predicate):
            _reject()
        if has_name:
            name = predicate["name"]
            if type(name) is not str or name not in fields[field]:
                _reject()
            _check_trimmed(predicate["value"], 256)
        if "subject" in predicate:
            _check_trimmed(predicate["subject"], 256)
    return identifiers


def _check_expression(expression, identifiers, references, depth, nodes, active):
    if depth > 12:
        _reject()
    nodes[0] += 1
    if nodes[0] > 96:
        _reject()

    if type(expression) is str:
        if expression not in identifiers:
            _reject()
        references.add(expression)
        return
    _check_dictionary(expression)
    if len(expression) != 1:
        _reject()

    marker = id(expression)
    if marker in active:
        _reject()
    active.add(marker)
    try:
        operator = next(iter(expression))
        operand = expression[operator]
        if operator in _BRANCH_OPERATORS:
            if type(operand) is not list or not operand:
                _reject()
            operand_marker = id(operand)
            if operand_marker in active:
                _reject()
            active.add(operand_marker)
            try:
                for child in operand:
                    _check_expression(
                        child, identifiers, references, depth + 1, nodes, active
                    )
            finally:
                active.remove(operand_marker)
        elif operator in _SINGLE_OPERATORS:
            _check_expression(
                operand, identifiers, references, depth + 1, nodes, active
            )
        else:
            _reject()
    finally:
        active.remove(marker)


def _copy_expression(expression):
    if type(expression) is str:
        return expression
    operator = next(iter(expression))
    operand = expression[operator]
    if operator in _BRANCH_OPERATORS:
        return {operator: [_copy_expression(child) for child in operand]}
    return {operator: _copy_expression(operand)}


def _validate(plan, fields):
    _check_fields(fields)
    _check_dictionary(plan)
    if set(plan) != _REQUIRED_PLAN_KEYS:
        _reject()

    identifiers = _check_predicates(plan["predicates"], fields)
    references = set()
    _check_expression(plan["expression"], identifiers, references, 1, [0], set())
    if references != identifiers:
        _reject()

    predicates = [
        {key: value for key, value in predicate.items()}
        for predicate in plan["predicates"]
    ]
    return {
        "predicates": predicates,
        "expression": _copy_expression(plan["expression"]),
    }


def validate_plan(plan, fields):
    try:
        return _validate(plan, fields)
    except ValueError:
        raise ValueError("invalid plan") from None
