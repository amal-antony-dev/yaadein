"""The gift's looks (M5 slice 3): one list in Python (core/styles.py) and one in the player (runtime/styles.ts), kept
the same; the Director is offered every look and must pick a font that goes with it."""

import re
import typing
from pathlib import Path

from yaadein.builder import design as D
from yaadein.core import styles

TS = (Path(__file__).parents[1] / "player" / "src" / "runtime" / "styles.ts").read_text()


def test_python_and_the_player_name_the_same_styles_and_families():
    block = TS[TS.index("export const STYLES"):TS.index("};", TS.index("export const STYLES"))]
    player = dict(re.findall(r"^\s+(\w+):\s+\{ family: \"(\w+)\"", block, re.M))
    assert player == {name: s.family for name, s in styles.STYLES.items()}
    assert set(typing.get_args(D.Theme.model_fields["style"].annotation)) == set(styles.NAMES)


def test_the_director_sees_every_look():
    system = D.P.render("design_system", photos="", styles=styles.menu())
    for name, s in styles.STYLES.items():
        assert f"{name}: {s.looks}" in system


def test_a_font_that_doesnt_go_with_the_look_is_an_issue():
    for style, font, ok in [("toon", "rounded", True), ("watercolour", "sans_clean", False), ("watercolour", "handwritten", True)]:
        theme = D.Theme(style=style, palette=["#14213d", "#fca311", "#f1e9da"], lighting="warm", font=font, music_mood="soft")
        design = D.GiftDesign(theme=theme, pacing="slow", scenes=[], ending="x")
        found = [i.rule for i in D.design_issues(design, _concept())]
        assert ("font_style" not in found) == ok, (style, font, found)


def _concept():
    from yaadein.concepts.schemas import Concept
    return Concept.model_construct(scenes=[])
