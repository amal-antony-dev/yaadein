"""The change protocol (loop 3): changes are refused when they hold a brief's people or words, nothing is judged
inside the noise band or without enough runs, a change that makes an objective worse (on practice or held-out
briefs) can't be accepted, extra cost needs a gain, and lessons that don't help are proposed for removal."""

import pytest

from yaadein import changes as C
from yaadein.core import harness


async def test_a_change_holding_a_briefs_people_or_words_is_refused(database):
    with pytest.raises(C.ChangeError, match="the name 'Kavu'"):
        await C.propose("lesson", "lessons.yaml#hidden", "aim better", "end the camera where Kavu sat")
    with pytest.raises(C.ChangeError, match="words from a brief"):
        await C.propose("prompt", "director.yaml#design_system", "more specific",
                        "mention that she laughed and said is this your seat")
    assert await C.propose("lesson", "lessons.yaml#hidden", "aim at framed views", "aim at a spot's framed view")


def test_the_noise_band_decides_what_counts():
    base = [0.70, 0.72, 0.68, 0.71]
    assert C.compare(base, [0.71, 0.70, 0.72], 1)[0] == "neutral"
    assert C.compare(base, [0.85, 0.88, 0.86], 1)[0] == "gain"
    assert C.compare(base, [0.50, 0.52, 0.55], 1)[0] == "worse"
    assert C.compare(base, [0.9, 0.9], 1)[0] == "unknown"                 # too few runs to judge
    assert C.compare([9000, 9100, 8900], [12000, 12500, 11800], -1)[0] == "worse"   # cost: lower is better


async def _measured(change_id, practice: dict, held_out: dict):
    for split, objs in (("practice", practice), ("held_out", held_out)):
        for objective, (base, new) in objs.items():
            await C.measure(None, split, objective, base)
            await C.measure(change_id, split, objective, new)


async def test_only_a_change_that_passes_every_gate_can_be_accepted(database):
    good = await C.propose("lesson", "lessons.yaml#cramped", "fewer cramped scenes", "end further back")
    await _measured(good, {"quality": ([3, 3.1, 2.9], [3.8, 3.9, 4.0]), "cost_tokens": ([10, 10.5, 9.8], [10.1, 10.2, 9.9])},
                    {"quality": ([3, 3.2, 2.8], [3.6, 3.5, 3.7])})
    assert (await C.gate(good))["passed"]
    await C.decide(good, "accept")

    costly = await C.propose("prompt", "author.yaml#system", "longer examples", "two more examples")
    await C.measure(costly, "practice", "quality", [3.0, 3.1, 2.9])
    await C.measure(costly, "practice", "cost_tokens", [20, 21, 19])
    await C.measure(costly, "held_out", "quality", [3.0, 3.2, 2.8])
    g = await C.gate(costly)
    assert not g["passed"] and any("costs more" in w for w in g["why"])
    with pytest.raises(C.ChangeError, match="gates haven't passed"):
        await C.decide(costly, "accept")
    await C.decide(costly, "reject", "no gain for twice the tokens")


async def test_a_change_never_confirmed_on_held_out_briefs_waits(database):
    cid = await C.propose("rule", "validate.py#hidden", "stricter", "MIN_SEEN 6/9")
    await C.measure(None, "practice", "quality", [3, 3.1, 2.9])
    await C.measure(cid, "practice", "quality", [3.9, 4.0, 3.8])
    assert any("held-out" in w for w in (await C.gate(cid))["why"])


async def test_lessons_that_dont_help_are_proposed_for_removal(database):
    async with harness.collecting(None):
        for i in range(12):
            harness.record("builder", "repair_outcome", rule="hidden", fixed=i < 3, lesson=True)      # 25% with
            harness.record("builder", "repair_outcome", rule="too_small", fixed=i < 9, lesson=False)  # 75% without
            harness.record("builder", "repair_outcome", rule="cramped", fixed=i < 11, lesson=True)    # 92% with
    out = dict(await C.prune_lessons())
    assert "hidden" in out and "cramped" not in out
