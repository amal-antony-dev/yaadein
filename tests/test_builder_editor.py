"""The Editor: one repair summary from many findings: merged across phone and laptop, grouped by objective (what
breaks the gift first), with the lesson we have for a rule, once."""

from yaadein.builder import editor as E
from yaadein.builder.state import Issue


def issue(path, rule, msg):
    return Issue(path=path, rule=rule, message=msg)


FINDINGS = [
    issue("scene1:phone:packet", "hidden", "when the camera settles, 'packet' is hidden behind something"),
    issue("scene1:laptop:packet", "hidden", "when the camera settles, 'packet' is hidden behind something"),
    issue("scene1:phone:scene1.line1", "text_off_screen", "the text 'scene1.line1' runs off the screen"),
    issue("scene1:phone", "dead_interaction", "a tap on 'packet' does nothing"),
]


def test_the_same_problem_on_two_screens_is_one_line():
    merged = E.merge(FINDINGS)
    hidden = [views for f, views in merged if f.rule == "hidden"]
    assert hidden == [["phone", "laptop"]] and len(merged) == 3


def test_the_summary_puts_what_breaks_the_gift_first_and_adds_a_lesson_once():
    text = E.summary(FINDINGS + [issue("scene1:phone:cup", "hidden", "when the camera settles, 'cup' is hidden")])
    lines = text.splitlines()
    assert lines[0] == "What breaks the gift:" and "a tap on 'packet' does nothing" in lines[1]
    assert text.index("Framing:") < text.index("Texts:")
    assert "(on the phone and the laptop)" in text
    assert text.count("Lesson: Aim the camera at the SPOT") == 1          # two hidden props, one lesson


def test_every_lesson_names_a_rule_the_checks_use():
    rules = set().union(*(r for _, r in E.OBJECTIVES))
    assert set(E.lessons()) <= rules and E.lessons()
