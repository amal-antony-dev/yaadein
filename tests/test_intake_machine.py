"""State machine rules: no DB, no model."""

from yaadein.intake.machine import MAX_FOLLOW_UPS, MAX_QUESTIONS, IntakeState, Snapshot, Topic
from yaadein.intake.topics import topics_for


def snap(topics=(), answers=(), facts=(), checkpoint=None, relationship="Partner", occasion="Birthday", limit=None):
    state = IntakeState(phase="interview", topics=[Topic(**t) for t in topics], checkpoint=checkpoint, topic_limit=limit)
    return Snapshot(state=state, topics=topics_for(relationship, occasion), answers=list(answers), facts=list(facts))


def ans(seq, slot, tapped=False, skipped=False):
    return {"id": seq + 1, "seq": seq, "slot": slot, "move": "x", "question": f"q{seq}", "answer": "a",
            "tapped": tapped, "skipped": skipped}


def fact(seq, slot, specific=False, emotional=False):
    return {"answer_seq": seq, "slot": slot, "specific": specific, "emotional": emotional, "label": "l"}


def test_first_turn_must_open_a_topic():
    assert snap().allowed_moves() == ["new_topic"]


def test_tap_forces_follow_up():
    s = snap(topics=[{"slot": "how_met"}], answers=[ans(0, "how_met", tapped=True)])
    assert s.allowed_moves() == ["follow_up"]


def test_follow_ups_are_capped():
    s = snap(topics=[{"slot": "how_met", "follow_ups": MAX_FOLLOW_UPS}], answers=[ans(0, "how_met")])
    assert "follow_up" not in s.allowed_moves()


def test_skip_moves_on():
    s = snap(topics=[{"slot": "how_met"}], answers=[ans(0, "how_met", skipped=True)])
    assert "follow_up" not in s.allowed_moves()


def test_coverage_needs_required_topic():
    facts = [fact(0, "how_met", specific=True), fact(1, "favourite_memory", emotional=True),
             fact(2, "meaningful_place")]
    s = snap(answers=[ans(0, "how_met"), ans(1, "favourite_memory"), ans(2, "meaningful_place")], facts=facts)
    assert s.base_coverage() and not s.coverage_ok()           # what_you_love missing
    assert s.unused_slots() == ["what_you_love"]               # so it's forced next


def test_skipping_required_topic_counts_as_done():
    facts = [fact(0, "how_met", specific=True), fact(1, "favourite_memory", emotional=True),
             fact(2, "meaningful_place")]
    answers = [ans(0, "how_met"), ans(1, "favourite_memory"), ans(2, "meaningful_place"),
               ans(3, "what_you_love", skipped=True)]
    assert snap(answers=answers, facts=facts).coverage_ok()


def test_apology_requires_what_they_should_know():
    t = topics_for("Partner", "Apology")
    assert "want_them_to_know" in t.required and "what_happened" in t.slots


def test_family_starts_from_childhood_not_how_met():
    t = topics_for("Mother", "Birthday")
    assert "childhood_memory" in t.slots and "how_met" not in t.slots


def test_cap_forces_finish():
    s = snap(answers=[ans(i, "favourite_memory") for i in range(MAX_QUESTIONS)])
    assert s.allowed_moves() == ["finish"]


def test_checkpoint_only_at_topic_boundary():
    facts = [fact(0, "how_met", specific=True), fact(1, "what_you_love", emotional=True), fact(2, "inside_joke")]
    s = snap(topics=[{"slot": "inside_joke"}],
             answers=[ans(0, "how_met"), ans(1, "what_you_love"), ans(2, "inside_joke")], facts=facts)
    assert s.coverage_ok()
    assert s.checkpoint_due("new_topic") and not s.checkpoint_due("follow_up")


def test_share_more_limits_topics_and_blocks_early_finish():
    facts = [fact(0, "how_met", specific=True), fact(1, "what_you_love", emotional=True), fact(2, "inside_joke")]
    s = snap(topics=[{"slot": "how_met", "closed": True}, {"slot": "what_you_love", "closed": True},
                     {"slot": "inside_joke", "closed": True}],
             answers=[ans(0, "how_met"), ans(1, "what_you_love"), ans(2, "inside_joke")], facts=facts,
             checkpoint="more", limit=5)
    assert "finish" not in s.allowed_moves() and s.unused_slots()


def test_state_round_trips_through_json():
    st = IntakeState(phase="checkpoint", topics=[Topic("how_met", 1, True)], checkpoint="more", topic_limit=5)
    assert IntakeState.from_json(st.to_json()) == st
