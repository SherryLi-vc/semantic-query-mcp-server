"""Offline FastEmbed with memory or isolated company Qdrant collections."""

import hashlib
import os
from ..collection_session import temporary_collection
from ..point_ack import verify_points
from copy import deepcopy
from ..passage_spans import split
from ..passage_batches import encode as encode_passages
from ..asset_manifest import parse_manifest
from pathlib import Path
from ..retrieval_scope import PointScope
from ..retrieval_inputs import retrieval_texts, dense_vector, sparse_vector
from ..gates import fingerprint
from ..index_order import positions
from ..query_lanes import assemble
from itertools import islice

DENSE = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
SPARSE = "Qdrant/bm25"
MANIFEST = Path(__file__).resolve().parents[3] / "scripts/retrieval-assets.json"


def verify_assets(root):
    root = Path(root)
    spec = parse_manifest(MANIFEST.read_bytes())
    if (
        root.is_symlink()
        or not root.is_dir()
        or {p.name for p in root.iterdir()} != set(spec)
    ):
        raise ValueError("unexpected asset root")
    root = root.resolve(strict=True)
    for kind, entry in spec.items():
        folder = root / kind
        if (
            folder.is_symlink()
            or not folder.is_dir()
            or {p.name for p in folder.iterdir()} != set(entry["files"])
        ):
            raise ValueError("unexpected model directory contents")
        for filename, meta in entry["files"].items():
            p = folder / filename
            if (
                p.is_symlink()
                or not p.is_file()
                or p.stat().st_nlink != 1
                or p.stat().st_size != meta["size"]
            ):
                raise ValueError("invalid model file")
            with p.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != meta["sha256"]:
                    raise ValueError("model integrity failure")
    return root


COMPANY_URL = "http://qdrant:6333"
SERVER_VERSION = "1.20.3"


def backend():
    mode = os.environ.get("SQ_QDRANT_MODE", "memory")
    if mode not in ("memory", "company"):
        raise ValueError("invalid Qdrant backend")
    return mode


def open_index(mode):
    from qdrant_client import QdrantClient

    if mode == "memory":
        return QdrantClient(":memory:")
    if mode != "company":
        raise ValueError("invalid Qdrant backend")
    client = QdrantClient(
        url=COMPANY_URL,
        check_compatibility=False,
        timeout=15,
        trust_env=False,
        follow_redirects=False,
    )
    try:
        if client.info().version != SERVER_VERSION:
            raise ValueError("unexpected company Qdrant version")
        return client
    except BaseException:
        client.close()
        raise


class Embeddings:
    def __init__(self, root):
        self.backend = backend()
        root = verify_assets(root)
        from fastembed import TextEmbedding, SparseTextEmbedding

        common = dict(
            local_files_only=True, threads=1, providers=["CPUExecutionProvider"]
        )
        self.dense = TextEmbedding(
            model_name=DENSE, specific_model_path=str(root / "dense"), **common
        )
        self.sparse = SparseTextEmbedding(
            model_name=SPARSE, specific_model_path=str(root / "sparse"), **common
        )
        identity = MANIFEST.read_bytes()
        if self.backend == "company":
            identity += b"\x00company-qdrant:" + SERVER_VERSION.encode("ascii")
        self.version = hashlib.sha256(identity).hexdigest()

        # Keep FastEmbed's tokenizer untouched. Use its own offsets, not byte
        # counts or translated text, to produce overlapping dense passages.
        self.tokenizer = self.dense.model.tokenizer
        self.windows = deepcopy(self.tokenizer)
        self.windows.no_padding()
        self.windows.enable_truncation(32, stride=8)

    def passages(self, text):
        if len(text) > 131072:
            raise ValueError("oversize dense input, use exhaustive search")
        if not self.tokenizer.encode(text).overflowing:
            return [text]
        head = self.windows.encode(text, add_special_tokens=False)
        parts = [head, *head.overflowing]
        spans = ((part.offsets[0][0], part.offsets[-1][1]) for part in parts)
        chunks = split(text, spans)
        if any(self.tokenizer.encode(chunk).overflowing for chunk in chunks):
            raise ValueError("dense passage truncated")
        return chunks

    def vectors(self, texts, *, queries=False, groups=None):
        from qdrant_client import models

        encode = "query_embed" if queries else "embed"
        embed = getattr(self.dense, encode)
        if groups is None:
            dense = (dense_vector(v, 384) for v in embed(texts))
        else:
            dense = encode_passages(
                groups, lambda batch: (dense_vector(v, 384) for v in embed(batch))
            )
        sparse = getattr(self.sparse, encode)(texts)
        for _, d, s in zip(texts, dense, sparse, strict=True):
            yield (
                d,
                models.SparseVector(**sparse_vector(s.indices, s.values)),
            )


def retrieve(records, plan, embedder, *, limit, full_query=None, method="hybrid"):
    """Return a ranked ID candidate set. Never supply payload text as evidence."""
    from qdrant_client import models

    if (
        method not in ("dense", "sparse", "hybrid")
        or type(limit) != int
        or not 1 <= limit <= 1000
    ):
        raise ValueError("invalid retrieval parameters")
    filters = plan["metadata_filters"]
    # Local Qdrant resolves some tied scores by insertion position. Canonicalize
    # before batching, not after top-k truncation. Never reorder the source scan.
    rows_in = list(islice(records, 10001))
    order = positions(((r.id, r.source) for r in rows_in), filters)
    allowed = [rows_in[i] for i in order]
    if not allowed:
        return []
    texts = retrieval_texts(plan, full_query, max_queries=16)
    if not texts:
        raise ValueError("empty retrieval request")
    sha = fingerprint(allowed)
    scope = PointScope(allowed, sha)
    # One point per record keeps IDF, RRF votes and candidate budgets at
    # record granularity. Use multi-vectors only if a dense input overflows.
    groups = query_groups = None
    if method != "sparse" and isinstance(embedder, Embeddings):
        docs = []
        total = 0
        for row in allowed:
            parts = embedder.passages(row.text)
            total += len(parts)
            if total > 16384:
                raise ValueError("dense passage budget exceeded, use exhaustive search")
            docs.append(parts)
        queries = [embedder.passages(text) for text in texts]
        if total > len(allowed) or any(len(q) > 1 for q in queries):
            groups, query_groups = docs, queries
    config = {}
    if groups is not None:
        config["multivector_config"] = models.MultiVectorConfig(
            comparator=models.MultiVectorComparator.MAX_SIM
        )
    mode = embedder.backend if isinstance(embedder, Embeddings) else "memory"
    dense_config = models.VectorParams(
        size=384, distance=models.Distance.COSINE, **config
    )
    sparse_config = models.SparseVectorParams(modifier=models.Modifier.IDF)
    client = open_index(mode)
    with temporary_collection(
        client,
        vectors_config={"dense": dense_config},
        sparse_vectors_config={"bm25": sparse_config},
    ) as name:
        batch = 64 if groups is None else 16
        for start in range(0, len(allowed), batch):
            rows = allowed[start : start + batch]
            options = (
                {} if groups is None else {"groups": groups[start : start + batch]}
            )
            vectors = embedder.vectors([r.text for r in rows], **options)
            points = [
                models.PointStruct(
                    id=scope.point_id(r.id),
                    payload=scope.payload(r.id),
                    vector={"dense": d, "bm25": s},
                )
                for r, (d, s) in zip(rows, vectors, strict=True)
            ]
            receipt = client.upsert(collection_name=name, points=points, wait=True)
            if receipt.status != models.UpdateStatus.COMPLETED:
                raise ValueError("unconfirmed point update")
            if mode == "company":
                expected = [(scope.point_id(r.id), scope.payload(r.id)) for r in rows]
                observed = client.retrieve(
                    collection_name=name,
                    ids=[i for i, _ in expected],
                    with_payload=True,
                    with_vectors=False,
                )
                verify_points(expected, [(p.id, p.payload) for p in observed])
        if mode == "company" and client.count(
            collection_name=name, exact=True
        ).count != len(allowed):
            raise ValueError("unexpected indexed record count")
        must = {
            "snapshot_sha256": sha,
            **{("record_id" if k == "id" else k): v for k, v in filters.items()},
        }
        predicate = models.Filter(
            must=[
                models.FieldCondition(key=k, match=models.MatchValue(value=v))
                for k, v in must.items()
            ]
        )
        options = {} if query_groups is None else {"groups": query_groups}
        lanes = assemble(
            embedder.vectors(texts, queries=True, **options), len(texts), method
        )
        if not lanes:
            return []
        if len(lanes) > 1:
            options = dict(
                prefetch=[
                    models.Prefetch(query=v, using=k, filter=predicate, limit=limit)
                    for k, v in lanes
                ],
                query=models.FusionQuery(fusion=models.Fusion.RRF),
            )
        else:
            options = dict(using=lanes[0][0], query=lanes[0][1])
        hits = client.query_points(
            collection_name=name,
            query_filter=predicate,
            limit=limit,
            with_payload=True,
            with_vectors=False,
            **options,
        ).points
        return scope.resolve(hits, filters)
