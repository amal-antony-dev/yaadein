"""Retrieval that learns (M4), with the fake embedder: searches and outcomes are recorded once per transition,
phrases are generic and leakage-checked, and the ranking layers (track record, pair memory, exploration,
aliases) change results only when settings.retrieval_learning is on."""

import pytest

from yaadein import retrieval as R
from yaadein.builder import orchestrator as O
from yaadein.core.config import settings
from yaadein.core.db.repo import Q
from yaadein.retrieval import learning as L
from test_builder_design import CONCEPT
from test_retrieval import FakeModels

SHOWN = [{"ref": "kit:prop/desk_lamp@1", "rank": 1, "score": 3.0}, {"ref": "kit:prop/oil_lamp@1", "rank": 2, "score": 2.5}]


@pytest.fixture
async def build_id(database):
    R.reset()
    await R.sync_seed(FakeModels())
    async with database.acquire() as conn:
        gift = await conn.fetchval(Q.create_gift, "hash", {})
        await conn.execute("UPDATE gifts SET sender_name = 'Rohan', recipient_name = 'Kavya', nickname = 'Kavu' "
                           "WHERE id = $1", gift)
        concept = await conn.fetchrow(Q.insert_concept, gift, 1, 0, 1, None, "journey", CONCEPT.model_dump(), {}, None,
                                      "accepted")
        yield (await O.start(conn, gift, concept["id"]))["id"]
    R.reset()


def test_a_phrase_is_a_few_generic_words_and_names_never_pass():
    assert L.phrase("A small brass oil lamp on the temple shelf, glowing") == "brass oil lamp temple"
    assert L.leak_free("brass oil lamp temple", ["Rohan", "Kavu"])
    assert not L.leak_free("kavu lamp", ["Kavu"]) and not L.leak_free("lamp 2019", []) and not L.leak_free("", [])


async def test_a_search_is_counted_once_even_when_a_step_runs_again(build_id, database):
    for _ in range(2):
        await L.record_search(build_id, 0, "lamp", "prop", "a brass oil lamp on a shelf", SHOWN, "kit:prop/oil_lamp@1", "fits")
    row = await database.fetchrow("SELECT shown, chosen FROM kit_components WHERE ref = 'kit:prop/oil_lamp@1'")
    assert (row["shown"], row["chosen"]) == (1, 1)


async def test_outcomes_feed_the_pair_memory_and_the_aliases(build_id, database):
    await L.record_search(build_id, 0, "lamp", "prop", "a brass oil lamp on a shelf", SHOWN, "kit:prop/oil_lamp@1", "fits")
    await L.record_search(build_id, 0, "packet", "prop", "Kavu's snack packet", SHOWN, "kit:prop/desk_lamp@1", "fits")
    await L.contradicted(build_id, "lamp", "hidden")
    await L.contradicted(build_id, "lamp", "hidden")                         # once only
    await L.verified(build_id, ["Rohan", "Kavya", "Kavu"])
    oil = await database.fetchrow("SELECT contradicted, aliases FROM kit_components WHERE ref = 'kit:prop/oil_lamp@1'")
    assert oil["contradicted"] == 1 and oil["aliases"] == []                 # contradicted: no alias
    desk = await database.fetchrow("SELECT aliases FROM kit_components WHERE ref = 'kit:prop/desk_lamp@1'")
    assert desk["aliases"] == []                                             # "kavu snack packet" names a person
    pair = await database.fetchrow("SELECT * FROM kit_pair_stats WHERE ref = 'kit:prop/oil_lamp@1'")
    assert (pair["phrase"], pair["contradicted"]) == ("brass oil lamp shelf", 1)


def test_the_track_record_breaks_ties_and_never_a_clear_match():
    stats = {"good": {"verified_uses": 6, "contradicted": 0, "shown": 9}, "bad": {"verified_uses": 0, "contradicted": 4, "shown": 9}}
    close = L.adjust([("bad", 2.0), ("good", 1.9)], "prop", "q", stats, {}, 2)
    assert close[0][0] == "good"
    clear = L.adjust([("bad", 6.0), ("good", 1.0)], "prop", "q", stats, {}, 2)
    assert clear[0][0] == "bad"


def test_a_component_contradicted_for_a_use_is_pushed_down_for_that_use_only():
    stats = {r: {"verified_uses": 0, "contradicted": 0, "shown": 5} for r in ("a", "b")}
    pairs = {("prop", "brass oil lamp shelf", "a"): 2}
    assert L.adjust([("a", 2.0), ("b", 1.5)], "prop", "a brass oil lamp on a shelf", stats, pairs, 2)[0][0] == "b"
    assert L.adjust([("a", 2.0), ("b", 1.5)], "prop", "a reading lamp on a desk", stats, pairs, 2)[0][0] == "a"


def test_one_slot_goes_to_a_plausible_rarely_shown_component():
    stats = {"a": {"shown": 50}, "b": {"shown": 40}, "new": {"shown": 0}, "far": {"shown": 0}}
    out = [r for r, _ in L.adjust([("a", 5.0), ("b", 4.0), ("new", 2.0), ("far", -9.0)], "prop", "q", stats, {}, 2)]
    assert out == ["a", "new"]


async def test_ranking_is_unchanged_while_learning_is_off(build_id, monkeypatch):
    ix = await R.index(FakeModels())
    plain = [h.ref for h in ix.search("a small paper snack packet", "prop", "low_poly")]
    ix.pairs = {("prop", L.phrase("a small paper snack packet"), plain[0]): 3}
    assert [h.ref for h in ix.search("a small paper snack packet", "prop", "low_poly")] == plain
    monkeypatch.setattr(settings(), "retrieval_learning", True)
    assert [h.ref for h in ix.search("a small paper snack packet", "prop", "low_poly")][0] != plain[0]
