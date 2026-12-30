def recover_batches(ids, run, *, limit):
    """Isolate embedding failures within a bounded number of FIFO batch calls."""
    if type(ids) is not list or not 1 <= len(ids) <= 1024:
        raise ValueError("invalid arguments")
    if type(limit) is not int or not 1 <= limit <= 2047:
        raise ValueError("invalid arguments")
    if not callable(run):
        raise ValueError("invalid arguments")

    identifiers = set()
    for identifier in ids:
        if (
            type(identifier) is not str
            or not identifier
            or identifier != identifier.strip()
            or identifier in identifiers
        ):
            raise ValueError("invalid arguments")
        identifiers.add(identifier)

    successful = {}
    pending = [list(ids)]
    next_batch = 0
    calls = 0

    while next_batch < len(pending) and calls < limit:
        batch = pending[next_batch]
        next_batch += 1
        callback_ids = list(batch)
        calls += 1
        result = run(callback_ids)

        if len(callback_ids) != len(batch) or any(
            actual is not expected
            for actual, expected in zip(callback_ids, batch)
        ):
            raise ValueError("callback mutated its batch")

        if result is None:
            if len(batch) > 1:
                midpoint = len(batch) // 2
                pending.append(batch[:midpoint])
                pending.append(batch[midpoint:])
            continue

        if type(result) is not dict:
            raise ValueError("invalid callback result")
        if not result:
            continue
        if len(result) != len(batch):
            raise ValueError("invalid callback result")

        expected_ids = set(batch)
        for identifier, payload in result.items():
            if (
                type(identifier) is not str
                or identifier not in expected_ids
                or type(payload) is not str
                or not payload
            ):
                raise ValueError("invalid callback result")
        successful.update(result)

    return {
        identifier: successful[identifier]
        for identifier in ids
        if identifier in successful
    }
