"""The curator (M4), on a temporary copy of the kit with the fake embedder: the best passing attempt per component
becomes one proposal with findings for the reviewer; approving writes it into the kit as a candidate the Matcher
can retrieve; names can't collide; a near-copy can become a new version of a kit component; rejecting works."""

import shutil

import pytest

from yaadein import curator as C
from yaadein import retrieval as R
from yaadein.core import kit
from yaadein.core.config import ROOT
from test_builder_author import CODE, reply
from test_retrieval import FakeModels


@pytest.fixture
async def kitdir(database, tmp_path, monkeypatch):
    k = tmp_path / "kit"
    shutil.copytree(ROOT / "library" / "kit", k)
    monkeypatch.setattr(C, "KIT", k)
    monkeypatch.setattr(kit, "KIT_DIR", k)
    kit.catalogue.cache_clear()
    R.reset()
    await R.sync_seed(FakeModels())
    yield k
    kit.catalogue.cache_clear()
    R.reset()


async def attempt(database, name="paper_lantern_prop", score=4, code=CODE, build_id=None) -> int:
    out = reply(code=code)
    meta = {k: v for k, v in out.items() if k != "code"}
    return await database.fetchval(
        "INSERT INTO author_attempts (build_id, component, kind, attempt, brief, model, meta, code, screenshots, judge, "
        "passed) VALUES ($1, $2, 'prop', 1, '{}', 'fake', $3, $4, '[]', $5, true) RETURNING id",
        build_id, name, meta, code, {"model": "fake", "score": score, "problems": [], "looks_like_brief": True})


async def test_the_best_attempt_per_component_becomes_one_proposal(kitdir, database):
    await attempt(database, score=4)
    best = await attempt(database, name="low_poly_paper_lantern", score=5)
    await attempt(database, name="something_rough", score=3)                 # below the bar: not a candidate
    ids = await C.propose(FakeModels())
    rows = [await database.fetchrow("SELECT * FROM kit_proposals WHERE id = $1", i) for i in ids]
    assert [(r["name"], r["attempt_id"]) for r in rows] == [("paper_lantern", best)]
    assert {c["rule"] for c in rows[0]["checks"]} >= {"unverified"}
    assert await C.propose(FakeModels()) == []                                # nothing new the second time


def test_personal_content_and_long_texts_are_pointed_out():
    code = CODE.replace("export default", 'const NOTE = "Happy birthday Kavu, my love, you are my whole world";\nexport default')
    rules = [f.rule for f in C.personal_findings(code, "a lantern", ["Rohan", "Kavu"])]
    assert rules == ["personal_name", "long_text"]
    assert C.personal_findings(CODE, "a lantern", ["Kavuncu"]) == []


async def test_approving_puts_it_in_the_kit_where_the_matcher_can_find_it(kitdir, database):
    await attempt(database)
    (pid,) = await C.propose(FakeModels())
    ref = await C.approve(pid, models=FakeModels())
    assert ref == "kit:prop/paper_lantern@1"
    c = kit.catalogue()[ref]
    assert c.status == "candidate" and c.animations == ["light_up"]
    assert (kitdir / "prop" / "paper_lantern" / "1" / "index.tsx").read_text().startswith("// kit:prop/paper_lantern@1")
    row = await database.fetchrow("SELECT status, source FROM kit_components WHERE ref = $1", ref)
    assert row["status"] == "candidate" and row["source"]["proposal"] == pid
    ix = await R.index(FakeModels())
    assert ix.search("a small paper lantern that lights up", "prop", "low_poly")[0].ref == ref
    with pytest.raises(C.CuratorError, match="isn't pending"):
        await C.approve(pid, models=FakeModels())


async def test_names_never_collide_and_a_near_copy_can_be_a_new_version(kitdir, database):
    await attempt(database, name="snack_packet")
    (pid,) = await C.propose(FakeModels())
    with pytest.raises(C.CuratorError, match="already exists"):
        await C.approve(pid, models=FakeModels())
    before = max(int(c.version) for c in kit.catalogue().values() if c.id == "kit:prop/snack_packet")
    ref = await C.approve(pid, version_of="kit:prop/snack_packet", models=FakeModels())
    assert ref == f"kit:prop/snack_packet@{before + 1}" and "kit:prop/snack_packet@1" in kit.catalogue()


async def test_rejecting(kitdir, database):
    await attempt(database)
    (pid,) = await C.propose(FakeModels())
    await C.reject(pid, "looks like a bag")
    assert (await database.fetchrow("SELECT status, note FROM kit_proposals WHERE id = $1", pid))["note"] == "looks like a bag"
    with pytest.raises(C.CuratorError):
        await C.reject(pid)


def test_kit_names_drop_style_and_kind_words():
    assert C.clean_name("low_poly_paper_lantern_prop") == "paper_lantern"
    assert C.clean_name("soft_light_beams_fx") == "soft_light_beams"


async def test_look_alikes_among_the_proposals_are_pointed_out(kitdir, database):
    await attempt(database, name="paper_lantern_prop")
    await attempt(database, name="warm_paper_lantern")
    ids = await C.propose(FakeModels())
    checks = [await database.fetchval("SELECT checks FROM kit_proposals WHERE id = $1", i) for i in ids]
    assert all("similar_proposal" in {c["rule"] for c in cs} for cs in checks)


async def test_a_candidate_becomes_stable_only_after_enough_verified_uses(kitdir, database):
    await attempt(database)
    (pid,) = await C.propose(FakeModels())
    ref = await C.approve(pid, models=FakeModels())
    with pytest.raises(C.CuratorError, match="verified uses"):
        await C.promote(ref, models=FakeModels())
    assert await C.stable_ready() == []
    await database.execute("UPDATE kit_components SET verified_uses = $2 WHERE ref = $1", ref, C.STABLE_USES)
    assert [r["ref"] for r in await C.stable_ready()] == [ref]
    await C.promote(ref, models=FakeModels())
    assert kit.catalogue()[ref].status == "stable"
    assert await database.fetchval("SELECT status FROM kit_components WHERE ref = $1", ref) == "stable"


async def test_an_approved_component_brings_its_models_and_credits(kitdir, database, tmp_path, monkeypatch):
    import json as _json
    from yaadein.core import storage
    from yaadein.core.config import settings
    monkeypatch.setattr(settings(), "storage_dir", tmp_path / "storage")
    storage.put("author-assets/x/models/lantern_0.glb", b"glb")
    storage.put("author-assets/x/assets.json", _json.dumps([{"file": "models/lantern_0.glb", "licence": "CC0 1.0"}]).encode())
    aid = await attempt(database)
    await database.execute("UPDATE author_attempts SET meta = meta || $2 WHERE id = $1", aid,
                           {"assets": {"key": "author-assets/x", "models": [{"file": "models/lantern_0.glb"}]}})
    (pid,) = await C.propose(FakeModels())
    await C.approve(pid, models=FakeModels())
    folder = kitdir / "prop" / "paper_lantern" / "1"
    assert (folder / "models" / "lantern_0.glb").read_bytes() == b"glb"
    assert _json.loads((folder / "assets.json").read_text())[0]["licence"] == "CC0 1.0"


async def test_pruning_proposes_and_deprecating_retires(kitdir, database):
    await database.execute("UPDATE kit_components SET shown = 25, chosen = 0 WHERE ref = 'kit:prop/desk_lamp@1'")
    await database.execute("UPDATE kit_components SET contradicted = 4, verified_uses = 1 WHERE ref = 'kit:fx/petals@1'")
    proposed = dict(await C.prune_candidates())
    assert "never chosen" in proposed["kit:prop/desk_lamp@1"] and "contradicted 4" in proposed["kit:fx/petals@1"]
    await C.deprecate("kit:prop/desk_lamp@1", models=FakeModels())
    assert kit.catalogue()["kit:prop/desk_lamp@1"].status == "deprecated"
    ix = await R.index(FakeModels())
    assert "kit:prop/desk_lamp@1" not in [h.ref for h in ix.search("a reading lamp", "prop", None, k=20)]
