"""Internal query-call ledger invariants for live and archived pages."""


def _available(snapshot):
    if (
        type(snapshot) != dict
        or set(snapshot) != {"cap", "spent", "reserved", "available"}
        or any(type(v) != int or v < 0 for v in snapshot.values())
    ):
        raise ValueError("invalid call accounting")
    return snapshot["cap"] - snapshot["spent"] - snapshot["reserved"]


def validate_accounting(budget):
    """Validate one snapshot. Shared reservations and process restarts can change totals between pages."""
    if type(budget) is not dict:
        raise ValueError("invalid call accounting")
    local = budget.copy()
    if "tenant_budget" in local:
        tenant = local.pop("tenant_budget")
        if (
            _available(tenant) != tenant["available"]
            or min(_available(local), tenant["available"]) != local["available"]
        ):
            raise ValueError("inconsistent tenant accounting")
    elif _available(local) != local["available"]:
        raise ValueError("inconsistent call accounting")
