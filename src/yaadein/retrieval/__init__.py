"""Retrieval over the kit (M4, DESIGN.md §4.3.1): which kit components could realise a designed element.

- **Postgres is the source of truth** (`kit_components`): every component version, its card text, its metadata, and
  its card's vectors (dense and sparse), so an index can be rebuilt without embedding anything again.
- **The index is Qdrant**, built per process from Postgres (`:memory:` local mode): Qdrant's folder mode allows one
  process at a time and we run several workers. A Qdrant server can replace it later without other changes.
- **Search for one element:** filters (kind, usable status, style) → a dense search (meaning) and a sparse BM25
  search (keywords), fused (reciprocal rank) → a local cross-encoder reranks → the top K refs.
- **Local models only** (fastembed, CPU; files in var/models): nothing about a gift leaves the machine. Cards hold no
  personal content anyway (generic descriptions; the curator checks gift components before they enter the kit).

`sync_seed()` loads library/kit into Postgres (idempotent); `Index.build()` loads Postgres into Qdrant.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

from yaadein.core import kit, styles
from yaadein.core.config import ROOT, settings
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.schemas.scene import KitComponent

log = logging.getLogger(__name__)
MODELS = ROOT / "var" / "models"
DENSE, SPARSE, RERANK = "BAAI/bge-small-en-v1.5", "Qdrant/bm25", "Xenova/ms-marco-MiniLM-L-6-v2"
USABLE = ("stable", "candidate")
TOP_K = 6
PREFETCH = 20
COLLECTION = "kit"


# ---- the card -----------------------------------------------------------------------------------------------------

def card(c: KitComponent, aliases: list[str] | None = None) -> str:
    """What a component is, in words a search can match against a designed element. Made by code from its metadata."""
    parts = [f"{c.kind}: {c.description.strip().rstrip('.')}"]
    if c.shows:
        parts.append("shows " + "; ".join(c.shows))
    props = c.params.get("properties", {})
    if props:
        parts.append("options " + "; ".join(
            f"{n} ({', '.join(map(str, s['enum']))})" if s.get("enum") else n for n, s in props.items()))
    if c.animations:
        parts.append("can " + ", ".join(a.replace("_", " ") for a in c.animations))
    places = [n for n, a in c.anchors.items() if not n.endswith(".view")]
    if places:
        parts.append("spots " + ", ".join(p.replace("_", " ").replace(".", " ") for p in places))
    if c.footprint:
        parts.append(f"about {c.footprint[0]:.2f} x {c.footprint[1]:.2f} m")
    if aliases:                       # learned: generic phrases it was verified for (only with retrieval_learning)
        parts.append("also used for " + "; ".join(aliases))
    return ". ".join(parts)


# ---- the models -----------------------------------------------------------------------------------------------------

class Embedders(Protocol):
    def dense(self, texts: Sequence[str]) -> list[list[float]]: ...
    def sparse(self, texts: Sequence[str]) -> list[tuple[list[int], list[float]]]: ...
    def rerank(self, query: str, docs: Sequence[str]) -> list[float]: ...


class LocalModels:
    """fastembed on the CPU, loaded on first use (a few seconds), shared by the process."""

    def __init__(self) -> None:
        from fastembed import SparseTextEmbedding, TextEmbedding
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        self._dense = TextEmbedding(DENSE, cache_dir=str(MODELS))
        self._sparse = SparseTextEmbedding(SPARSE, cache_dir=str(MODELS))
        self._rerank = TextCrossEncoder(RERANK, cache_dir=str(MODELS))

    def dense(self, texts):
        return [v.tolist() for v in self._dense.embed(list(texts))]

    def sparse(self, texts):
        return [(v.indices.tolist(), v.values.tolist()) for v in self._sparse.embed(list(texts))]

    def rerank(self, query, docs):
        return list(self._rerank.rerank(query, list(docs)))


@lru_cache
def local_models() -> LocalModels:
    return LocalModels()


# ---- Postgres: the source of truth --------------------------------------------------------------------------------

def _location(c: KitComponent) -> str:
    kind, name = c.id.split(":", 1)[1].split("/")
    return f"repo:library/kit/{kind}/{name}/{c.version}"


async def sync_seed(models: Embedders | None = None) -> int:
    """Upsert every library/kit component version into kit_components, embedding cards that changed. Returns how
    many were (re)embedded."""
    models = models or local_models()
    kit.catalogue.cache_clear()
    rows = {r["ref"]: r for r in await db.fetch(Q.list_kit_cards)}
    learn = settings().retrieval_learning

    def text(c: KitComponent) -> str:
        return card(c, list(rows[c.ref]["aliases"]) if learn and c.ref in rows else None)
    changed = [c for c in kit.catalogue().values() if c.id.startswith("kit:")
               and (c.ref not in rows or rows[c.ref]["card"] != text(c) or rows[c.ref]["status"] != c.status)]
    if not changed:
        return 0
    texts = [text(c) for c in changed]
    dense, sparse = models.dense(texts), models.sparse(texts)
    async with db.acquire() as conn, conn.transaction():
        for c, text, d, (si, sv) in zip(changed, texts, dense, sparse):
            await conn.execute(Q.upsert_kit_component, c.ref, c.id, str(c.version), c.kind, c.status, text,
                               c.model_dump(mode="json"), _location(c), {"seed": True}, d, {"indices": si, "values": sv})
    return len(changed)


# ---- the index ------------------------------------------------------------------------------------------------------

@dataclass
class Hit:
    ref: str
    score: float
    card: str


@dataclass
class Index:
    """Qdrant in memory, loaded from kit_components. One per process (see `index()`)."""
    models: Embedders
    client: object = None
    cards: dict[str, str] = field(default_factory=dict)
    stats: dict = field(default_factory=dict)        # ref -> track record (retrieval learning)
    pairs: dict = field(default_factory=dict)        # (kind, phrase, ref) -> contradictions

    async def build(self) -> int:
        from qdrant_client import QdrantClient, models as qm
        rows = [r for r in await db.fetch(Q.list_kit_index) if not kit.superseded(r["ref"])]   # newest stable only
        client = QdrantClient(":memory:")
        dim = len(rows[0]["dense"]) if rows else 384
        client.create_collection(COLLECTION, vectors_config={"dense": qm.VectorParams(size=dim, distance=qm.Distance.COSINE)},
                                 sparse_vectors_config={"bm25": qm.SparseVectorParams(modifier=qm.Modifier.IDF)})
        if rows:
            client.upsert(COLLECTION, points=[qm.PointStruct(
                id=i, vector={"dense": list(r["dense"]),
                              "bm25": qm.SparseVector(indices=r["sparse"]["indices"], values=r["sparse"]["values"])},
                payload={"ref": r["ref"], "kind": r["kind"], "status": r["status"],
                         "styles": r["meta"].get("styles") or []}) for i, r in enumerate(rows)])
        self.client, self.cards = client, {r["ref"]: r["card"] for r in rows}
        from yaadein.retrieval import learning
        self.stats, self.pairs = await learning.load()
        return len(rows)

    def search(self, query: str, kind: str, style: str | None = None, k: int | None = None) -> list[Hit]:
        from qdrant_client import models as qm
        k = k or TOP_K
        must = [qm.FieldCondition(key="kind", match=qm.MatchValue(value=kind)),
                qm.FieldCondition(key="status", match=qm.MatchAny(any=list(USABLE)))]
        if style:     # a component that names no styles works with any; a later style uses its family's components
            must.append(qm.Filter(should=[qm.FieldCondition(key="styles", match=qm.MatchAny(any=list(
                                              dict.fromkeys([style, styles.family(style)])))),
                                          qm.IsEmptyCondition(is_empty=qm.PayloadField(key="styles"))]))
        flt = qm.Filter(must=must)
        (d,), ((si, sv),) = self.models.dense([query]), self.models.sparse([query])
        res = self.client.query_points(COLLECTION, prefetch=[
            qm.Prefetch(query=d, using="dense", filter=flt, limit=PREFETCH),
            qm.Prefetch(query=qm.SparseVector(indices=si, values=sv), using="bm25", filter=flt, limit=PREFETCH)],
            query=qm.FusionQuery(fusion=qm.Fusion.RRF), limit=PREFETCH, with_payload=True).points
        refs = [p.payload["ref"] for p in res]
        if not refs:
            return []
        scores = [float(x) for x in self.models.rerank(query, [self.cards[r] for r in refs])]
        if settings().retrieval_learning:
            from yaadein.retrieval import learning
            ranked = learning.adjust(list(zip(refs, scores)), kind, query, self.stats, self.pairs, k)
        else:
            ranked = sorted(zip(refs, scores), key=lambda x: -x[1])[:k]
        return [Hit(ref=r, score=float(s), card=self.cards[r]) for r, s in ranked]


_index: Index | None = None


async def index(models: Embedders | None = None) -> Index | None:
    """This process's index, built on first use. None if the kit table is empty (not synced yet): the Matcher then
    shows the whole kit, as before M4."""
    global _index
    if _index is None:
        if not await db.fetchval(Q.count_kit_components):
            return None                         # nothing synced: don't load models for nothing
        built = Index(models or local_models())
        if await built.build() == 0:
            return None
        _index = built
    return _index


def reset() -> None:
    """Forget the index (after the kit changed: a sync, a promotion)."""
    global _index
    _index = None
