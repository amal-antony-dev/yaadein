"""Retrieval over the kit (M4), with a small fake embedder (no model downloads in tests): cards are made by code,
the seed kit syncs into Postgres idempotently, the index finds the right component for an element and respects
kind, status and style, the Matcher shows retrieved candidates per element (and the whole kit without an index),
and one object split into parts is flagged."""

import hashlib
import re

import pytest

from yaadein import retrieval as R
from yaadein.builder import match as M
from yaadein.core import kit

DIM = 128


def _tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 2]


def _h(word: str) -> int:
    return int(hashlib.md5(word.encode()).hexdigest()[:8], 16)


class FakeModels:
    """Bag of words: good enough to tell a train from a cliff, deterministic, instant."""

    def dense(self, texts):
        out = []
        for t in texts:
            v = [0.0] * DIM
            for w in _tokens(t):
                v[_h(w) % DIM] += 1.0
            out.append(v if any(v) else [1.0] + [0.0] * (DIM - 1))
        return out

    def sparse(self, texts):
        out = []
        for t in texts:
            counts: dict[int, float] = {}
            for w in _tokens(t):
                counts[_h(w) % 100_000] = counts.get(_h(w) % 100_000, 0) + 1.0
            out.append((list(counts), list(counts.values())) if counts else ([0], [0.0]))
        return out

    def rerank(self, query, docs):
        q = set(_tokens(query))
        return [len(q & set(_tokens(d))) for d in docs]


@pytest.fixture
async def synced(database):
    R.reset()
    assert await R.sync_seed(FakeModels()) == sum(c.id.startswith("kit:") for c in kit.catalogue().values())
    yield await R.index(FakeModels())
    R.reset()


def test_a_card_says_what_a_component_is_and_can_do():
    c = R.card(kit.catalogue()["kit:env/train_interior@1"])
    assert c.startswith("env: ") and "shows" in c and "seat left table" in c and ".view" not in c
    assert "can open" in R.card(kit.catalogue()["kit:prop/snack_packet@1"])


async def test_syncing_again_embeds_nothing(synced):
    assert await R.sync_seed(FakeModels()) == 0


@pytest.mark.parametrize("query, kind, expected", [
    ("inside a night train carriage with seats and a window", "env", "kit:env/train_interior@2"),
    ("a quiet hospital corridor with a bench", "env", "kit:env/quiet_corridor@1"),
    ("a small paper snack packet that opens", "prop", "kit:prop/snack_packet@1"),
    ("fireflies glowing in the dark", "fx", "kit:fx/fireflies@1"),
])
async def test_the_index_finds_the_component(synced, query, kind, expected):
    hits = synced.search(query, kind, "low_poly")
    assert hits[0].ref == expected and all(h.ref.split(":")[1].startswith(kind + "/") for h in hits)


async def test_drafts_never_come_back(synced):
    refs = [h.ref for h in synced.search("a plain test studio with a plinth", "env", None, k=20)]
    assert "kit:env/studio@1" not in refs and refs                     # the Author's studio is a draft


async def test_without_a_synced_kit_the_matcher_sees_everything(database):
    R.reset()
    from test_builder_match import SCENE
    shown = await M.candidates(SCENE, "low_poly")
    assert [c.ref for c in shown["setting"]] == [c.ref for c in M.find_kit_candidates("env")]


async def test_the_matcher_shows_retrieved_candidates_per_element(synced, monkeypatch):
    from test_builder_match import SCENE
    monkeypatch.setattr(R, "TOP_K", 2)
    shown = await M.candidates(SCENE, "low_poly")
    assert "kit:env/train_interior@2" in [c.ref for c in shown["setting"]]   # the newest stable version only
    assert "kit:env/train_interior@1" not in [c.ref for c in shown["setting"]]
    assert len(shown["setting"]) <= 2 and shown["camera"] == M.find_kit_candidates("cam")
    _, user = M.prompt(SCENE, "low_poly", None, shown)
    assert all(c.ref in user for c in shown["setting"])


def test_one_object_split_into_parts_is_flagged():
    from test_builder_match import brief, verdicts
    v = verdicts()
    for i, part in enumerate(["seat", "handlebars", "front_basket"]):
        v["verdicts"].append({"element": f"part_{i}", "verdict": "no", "brief": brief(name=f"scooter_{part}")})
    rules = [i.rule for i in M.match_issues(M.SceneMatch.model_validate(v), M_SCENE(), ["Rohan"])]
    assert "split_object" in rules
    two = M.SceneMatch.model_validate({"verdicts": [{"element": "a", "verdict": "no", "brief": brief(name="mango_bowl")},
                                                    {"element": "b", "verdict": "no", "brief": brief(name="low_poly_mango_jar")}]})
    assert M._split_objects(two) == {}                                    # two separate mango things are fine


def M_SCENE():
    from test_builder_match import SCENE
    return SCENE


def test_a_card_has_no_doubled_full_stop():
    assert ".." not in R.card(kit.catalogue()["kit:env/train_interior@1"])
