"""The script validator: the hand-written gift is valid, and each kind of Director mistake is caught by name."""

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from yaadein.builder.validate import validate
from yaadein.core.kit import catalogue
from yaadein.core.schemas.scene import Manifest, Script

GIFT = Path(__file__).parents[1] / "library" / "gifts" / "chennai-mail"
SCRIPT = json.loads((GIFT / "scene.json").read_text())
MANIFEST = json.loads((GIFT / "manifest.json").read_text())


def rules(script: dict = None, manifest: dict = None) -> list[str]:
    s = Script.model_validate(script or SCRIPT)
    m = Manifest.model_validate(manifest or MANIFEST)
    return [i.rule for i in validate(s, m, catalogue())]


def mutate(fn) -> dict:
    s = copy.deepcopy(SCRIPT)
    fn(s)
    return s


def test_the_hand_written_gift_is_valid():
    assert rules() == []


@pytest.mark.parametrize("change, expected", [
    (lambda s: s["scenes"][0]["environment"].update(use="kit:env/spaceship@1"), "unknown_component"),
    (lambda s: s["scenes"][0]["environment"].update(use="kit:prop/snack_packet@1"), "wrong_kind"),
    (lambda s: s["scenes"][0]["environment"]["params"].update(time="noon"), "bad_param"),
    (lambda s: s["scenes"][0]["environment"]["params"].update(colour="red"), "bad_param"),
    (lambda s: s["scenes"][0]["props"][0].update(at="luggage_rack"), "unknown_anchor"),
    (lambda s: s["scenes"][0]["props"][0].update(at="aisle"), "anchor_kind"),
    (lambda s: s["scenes"][0]["props"].extend([   # the table holds 2; this makes 3
        {"id": "cups", "use": "kit:prop/coffee_tumblers@1", "at": "seat_left.table"},
        {"id": "lamp", "use": "kit:prop/desk_lamp@1", "at": "seat_left.table"}]), "anchor_full"),
    (lambda s: s["scenes"][0]["timeline"].append({"at": "tap:suitcase", "do": "allow_continue"}), "unknown_target"),
    (lambda s: s["scenes"][2]["timeline"].append({"at": "camera_done", "do": "allow_continue"}) or
     s["scenes"][2]["timeline"].pop(0), "never_fires"),
    (lambda s: s["scenes"][1].update(timeline=[c for c in s["scenes"][1]["timeline"] if c["do"] != "allow_continue"]),
     "no_continue"),
    (lambda s: s["scenes"][0]["timeline"].append({"at": "start", "do": "show", "text": "train.line1"}), "missing_field"),
    (lambda s: s["scenes"][0]["timeline"].append({"at": "tap:snack", "do": "play", "target": "snack", "animation": "dance"}),
     "unknown_animation"),
    (lambda s: s["scenes"][0]["timeline"].append({"at": "start", "do": "show", "text": "train.line9",
                                                   "style": "kit:text/caption@1", "on": "screen.top"}), "unknown_text"),
    (lambda s: s["scenes"][0].update(signature=True), "signature_count"),
    (lambda s: s["theme"].update(style="photoreal"), "style_mismatch"),
    (lambda s: s["scenes"][0]["timeline"][0].update(**{"from": "window.glass"}), "anchor_kind"),
])
def test_each_mistake_is_caught_by_name(change, expected):
    assert expected in rules(mutate(change))


def test_text_limits_and_unused_texts_are_caught():
    m = copy.deepcopy(MANIFEST)
    m["editables"]["train.line1"]["value"] = "x" * 61
    m["editables"]["extra.line"] = {"value": "never shown", "max_chars": 40, "source": "concept"}
    found = rules(manifest=m)
    assert "text_too_long" in found and "unused_text" in found


@pytest.mark.parametrize("change", [
    lambda s: s["scenes"][0]["props"][0].update(offset=[0.5, 0, 0]),        # nudge too far
    lambda s: s["scenes"][0]["timeline"][0].update(at="whenever"),          # not a trigger
    lambda s: s["scenes"][0]["environment"].update(use="train_interior"),   # not a component reference
    lambda s: s["theme"].update(palette=["navy", "#fca311"]),               # not a hex colour
    lambda s: s["scenes"][0].update(sparkles=True),                         # unknown field
])
def test_malformed_scripts_are_rejected_at_parse_time(change):
    with pytest.raises(ValidationError):
        Script.model_validate(mutate(change))
