"""Commit complete JSON pages on top of the fixed count-event protocol."""

from .audit_chain import GENESIS, verify_chain
from .scope_proof import digest

VERSION = "semantic-query-page-2"


def page_digest(previous, page):
    """Bind every published field except the self-referential content tail."""
    return digest(
        [VERSION, previous, {k: v for k, v in page.items() if k != "audit_tail"}]
    )


def verify_pages(pages, expected):
    if not pages:
        raise ValueError("missing pages")
    previous = GENESIS
    for page in pages:
        if (
            not isinstance(page, dict)
            or page.get("audit_version") != VERSION
            or not isinstance(page.get("audit_event"), str)
            or not isinstance(page.get("event_tail"), str)
        ):
            raise ValueError("missing versioned audit receipt")
        previous = page_digest(previous, page)
        if page.get("audit_tail") != previous:
            raise ValueError("page content changed")
    if previous != expected:
        raise ValueError("unexpected content tail")
    return verify_chain(
        [page["audit_event"] for page in pages], pages[-1]["event_tail"]
    )
