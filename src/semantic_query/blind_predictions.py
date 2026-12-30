"""Collect validated blind prediction pages."""


def collect_predictions(expected_ids, pages):
    """Validate paginated judgments and return statuses with run metadata."""
    invalid = ValueError("invalid predictions input")
    if not isinstance(expected_ids, list) or not expected_ids:
        raise invalid
    if any(not isinstance(value, str) or not value.strip() for value in expected_ids):
        raise invalid
    try:
        if len(set(expected_ids)) != len(expected_ids):
            raise invalid
    except TypeError:
        raise invalid from None
    if not isinstance(pages, list) or not pages:
        raise invalid
    if any(not isinstance(page, dict) for page in pages):
        raise invalid

    predictions = {}
    model = None
    prompt_version = None
    size = len(expected_ids)
    position = 0
    for page_number, page in enumerate(pages):
        if (page.get("mode") != "exhaustive"
                or page.get("support") != "NOT_EVALUATED"
                or any(key in page for key in ("reason", "candidate_order", "review"))):
            raise invalid

        total = page.get("total")
        offset = page.get("offset")
        results = page.get("results")
        if type(total) is not int or total != size:
            raise invalid
        if type(offset) is not int or offset != position:
            raise invalid
        if not isinstance(results, list) or not results:
            raise invalid

        next_position = position + len(results)
        if next_position > size or "next_offset" not in page:
            raise invalid
        final = page_number == len(pages) - 1
        next_offset = page["next_offset"]
        execution = page.get("execution")
        if final:
            if next_position != size or next_offset is not None or execution != "COMPLETE":
                raise invalid
        elif (type(next_offset) is not int or next_offset != next_position
              or execution != "PARTIAL"):
            raise invalid

        for row in results:
            if not isinstance(row, dict):
                raise invalid
            if row.get("record_id") != expected_ids[position]:
                raise invalid
            if row.get("execution_status") != "SUCCESS":
                raise invalid
            status = row.get("overall_status")
            if status not in ("MATCH", "CONFLICT", "UNKNOWN"):
                raise invalid
            row_model = row.get("judgment_model")
            row_prompt = row.get("prompt_version")
            if (not isinstance(row_model, str) or not row_model.strip()
                    or not isinstance(row_prompt, str) or not row_prompt.strip()):
                raise invalid
            if model is None:
                model, prompt_version = row_model, row_prompt
            elif (row_model, row_prompt) != (model, prompt_version):
                raise invalid
            predictions[expected_ids[position]] = status
            position += 1

    return {
        "predictions": predictions,
        "model": model,
        "prompt_version": prompt_version,
    }
