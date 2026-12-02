"""The asset sourcer (M4), with Poly Pizza faked: the best-fitting CC0 models are stored once per component, the
Author is told about them, a passing component carries them (and their credits), and the curator copies them into
the kit. No network in tests."""

import json
from pathlib import Path

import pytest

from yaadein.builder import author as A
from yaadein.builder import player_build
from yaadein.builder import sourcer as SRC
from yaadein.builder.state import ComponentBrief
from yaadein.core import polypizza, storage
from yaadein.core import llm as llm_client
from yaadein.core.config import settings
from test_builder_author import BRIEF, CODE, GOOD_JUDGE, ctx, fake_render, reply  # noqa: F401 (fixture)
from test_builder_design import FakeModel

RESULTS = [{"ID": "m1", "Title": "Paper Lantern", "Tri Count": 400},
           {"ID": "m2", "Title": "Office Chair", "Tri Count": 300},
           {"ID": "m3", "Title": "Hanging Lantern", "Tri Count": 900}]


class Rerank:
    def rerank(self, query, docs):
        return [2.0 if "lantern" in d.lower() else -3.0 for d in docs]


@pytest.fixture
def fake_pizza(monkeypatch, tmp_path):
    monkeypatch.setattr(settings(), "storage_dir", tmp_path / "storage")
    monkeypatch.setattr(settings(), "polypizza_key", "test-key")
    fetched = []

    def fetch(model_id, folder: Path, name, what, max_tris=polypizza.MAX_TRIS):
        fetched.append(model_id)
        (folder / "models").mkdir(parents=True, exist_ok=True)
        (folder / "models" / f"{name}.glb").write_bytes(b"glb")
        m = next(r for r in RESULTS if r["ID"] == model_id)
        rec = {"file": f"models/{name}.glb", "title": m["Title"], "author": "someone", "licence": polypizza.CC0,
               "triangles": m["Tri Count"], "via": "Poly Pizza (https://poly.pizza)"}
        f = folder / "assets.json"
        f.write_text(json.dumps((json.loads(f.read_text()) if f.exists() else []) + [rec]))
        return rec
    monkeypatch.setattr(polypizza, "search", lambda q, limit=30, max_tris=polypizza.MAX_TRIS: list(RESULTS))
    monkeypatch.setattr(polypizza, "fetch", fetch)
    from yaadein import retrieval
    monkeypatch.setattr(retrieval, "local_models", lambda: Rerank())
    return fetched


async def test_the_best_fitting_models_are_stored_once(fake_pizza):
    assets = await SRC.source(BRIEF, "7-paper_lantern")
    assert fake_pizza == ["m1", "m3"]                                     # the chair doesn't fit a lantern brief
    assert [m["title"] for m in assets.models] == ["Paper Lantern", "Hanging Lantern"]
    assert storage.local_path(assets.key).joinpath("assets.json").exists()
    assert SRC.query_for(BRIEF) == "paper lantern"


async def test_no_key_effects_or_a_failing_search_mean_no_models(fake_pizza, monkeypatch):
    fx = ComponentBrief(id="light_beams", kind="fx", what="soft beams of light")
    assert (await SRC.source(fx, "t")).models == []
    monkeypatch.setattr(settings(), "polypizza_key", "")
    assert (await SRC.source(BRIEF, "t")).models == []
    monkeypatch.setattr(settings(), "polypizza_key", "k")

    def broken(*a, **k):
        raise OSError("offline")
    monkeypatch.setattr(polypizza, "search", broken)
    assert (await SRC.source(BRIEF, "t")).models == []


async def test_the_author_is_told_and_a_pass_carries_the_models(ctx, fake_pizza, monkeypatch, database):  # noqa: F811
    fake_render(monkeypatch, [[]])
    code = CODE.replace("export default", 'const MODEL = new URL("./models/paper_lantern_0.glb", import.meta.url).href;\n'
                                          "export default")
    fake = FakeModel([reply(code=code), GOOD_JUDGE])
    monkeypatch.setattr(llm_client, "complete_json", fake)
    await A.build_one(ctx, "paper_lantern")
    assert "READY-MADE MODELS" in fake.calls[0]["messages"][0]["content"]
    assert ctx.state.components["paper_lantern"].status == "done"
    own = player_build.components_dir(ctx.build_id) / "prop" / "paper_lantern" / "draft1"
    assert (own / "models" / "paper_lantern_0.glb").exists()
    assert json.loads((own / "assets.json").read_text())[0]["licence"] == polypizza.CC0
    meta = await database.fetchval("SELECT meta FROM author_attempts WHERE build_id = $1", ctx.build_id)
    assert meta["assets"]["models"][0]["file"] == "models/paper_lantern_0.glb"
