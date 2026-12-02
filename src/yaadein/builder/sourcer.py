"""The asset sourcer (M4): ready-made 3D models for an Author, from Poly Pizza, under the agreed terms (CC0 only,
attribution recorded in assets.json and shown in the gift's credits, files stored by us: core/polypizza.py).

Code decides, the Author chooses: before a prop's first attempt, code searches Poly Pizza with the brief's words,
the local reranker (retrieval) orders the results by how well their titles fit the brief, and the best few are
downloaded, compressed and stored once per component (storage: author-assets/...). The Author is told they are in
its component's models/ folder and may build around one with <KitModel>, or ignore them. Every attempt records
where its assets are, so a passing component carries them into the build, the package and (if approved) the kit.

Optional and soft: no Poly Pizza key, no network, no good match → no models, and the Author builds from geometry.
Effects never use models.
"""

import asyncio
import json
import logging
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from yaadein.core import harness, polypizza, storage
from yaadein.core.config import settings

log = logging.getLogger(__name__)
MAX_MODELS = 3
SEARCH_LIMIT = 20
MIN_SCORE = 0.0          # the cross-encoder's score: below this, the title doesn't fit the brief
STOP = {"a", "an", "the", "of", "with", "and", "that", "small", "low", "poly", "simple", "prop", "fx", "glowing", "warm"}


@dataclass
class Assets:
    """Models sourced for one component: stored under `key` (models/*.glb + assets.json), described for the Author."""
    key: str | None = None
    models: list[dict] = field(default_factory=list)    # {file, title, triangles, what}

    def copy_into(self, folder: Path) -> None:
        if not self.key:
            return
        src = storage.local_path(self.key)
        if src.is_dir():
            shutil.copytree(src, folder, dirs_exist_ok=True)


def query_for(brief) -> str:
    """Search words from the brief's name (the Matcher makes names like 'paper_lantern')."""
    words = [w for w in re.split(r"[_\W]+", brief.id.lower()) if w and w not in STOP]
    return " ".join(words[:3]) or brief.what.split(",")[0][:40]


def _slug(title: str, i: int) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:30]
    return f"{s or 'model'}_{i}"


async def source(brief, tag: str) -> Assets:
    """Up to MAX_MODELS models for a prop brief, stored under author-assets/<tag>-<id>/."""
    s = settings()
    if brief.kind != "prop" or not s.author_sources_models or not s.polypizza_key:
        return Assets()
    try:
        found = await asyncio.to_thread(polypizza.search, query_for(brief), SEARCH_LIMIT)
    except Exception as e:   # noqa: BLE001 (network, quota, API change: the Author builds without models)
        log.warning("sourcing for %s failed: %s", brief.id, e)
        harness.record("builder", "sourcing_failed", rule=type(e).__name__)
        return Assets()
    if not found:
        return Assets()
    from yaadein import retrieval
    scores = await asyncio.to_thread(retrieval.local_models().rerank, brief.what, [m["Title"] for m in found])
    best = [m for m, sc in sorted(zip(found, scores), key=lambda x: -x[1]) if sc > MIN_SCORE][:MAX_MODELS]
    if not best:
        return Assets()
    key = f"author-assets/{tag}-{uuid.uuid4().hex[:8]}"
    out = Assets(key=key)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for i, m in enumerate(best):
            name = _slug(m["Title"], i)
            try:
                rec = await asyncio.to_thread(polypizza.fetch, m["ID"], folder, name, brief.what[:80])
            except Exception as e:   # noqa: BLE001 (refused by the rules, or a download failed: skip it)
                log.info("model %s for %s not used: %s", m["ID"], brief.id, e)
                continue
            out.models.append({"file": rec["file"], "title": rec["title"], "triangles": rec["triangles"]})
        if not out.models:
            return Assets()
        for f in folder.rglob("*"):
            if f.is_file():
                storage.put(f"{key}/{f.relative_to(folder).as_posix()}", f.read_bytes())
    harness.record("builder", "sourced", rule="polypizza", models=len(out.models))
    return out


def describe(assets: Assets) -> str:
    return "\n".join(f"- {m['file']}: \"{m['title']}\" ({m['triangles']} triangles)" for m in assets.models)


def records(folder: Path) -> list[dict]:
    f = folder / "assets.json"
    return json.loads(f.read_text()) if f.exists() else []
