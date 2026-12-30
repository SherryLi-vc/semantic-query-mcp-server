"""Cache ranking IDs only. Each FastMCP instance owns its internal cache."""

from .rank_key import ranking_key
from .rank_cache import RankingCache
from .adapters.hybrid import retrieve


class Rankings:
    def __init__(self, capacity=8):
        if type(capacity) is not int or not 0 <= capacity <= 64:
            raise ValueError("invalid SQ_RANK_CACHE_SIZE")
        self.cache = RankingCache(capacity) if capacity else None

    def rank(
        self,
        records,
        plan,
        embedder,
        *,
        tenant,
        session,
        snapshot,
        model,
        prompt,
        full_query,
        limit,
    ):
        def compute():
            return retrieve(records, plan, embedder, limit=limit, full_query=full_query)

        if self.cache is None:
            return compute(), "DISABLED"
        key = ranking_key(
            tenant=tenant,
            session=session,
            snapshot=snapshot,
            plan=plan,
            model=model,
            prompt=prompt,
            context="same-record-v1",
            assets=embedder.version,
            full_query=full_query,
            limit=limit,
        )
        ids, hit = self.cache.get_or_compute(key, compute)
        return ids, "HIT" if hit else "MISS"
