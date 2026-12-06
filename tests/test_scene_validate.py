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


# ---- photos (M5) ---------------------------------------------------------------------------------------------------

def test_a_gift_with_photos_is_valid_and_each_photo_rule_is_caught():
    import photo_gift
    script, manifest = photo_gift.script_and_manifest()
    assert rules(script, manifest) == []                     # the caption counts as shown: its photo is shown

    s, m = copy.deepcopy(script), copy.deepcopy(manifest)
    s["scenes"][0]["props"][1]["params"]["photo"] = "p7"
    assert "unknown_photo" in rules(s, m)

    s = copy.deepcopy(script)
    s["scenes"][2]["props"].pop()                            # p2 no longer shown: it must not ship
    s["scenes"][2]["timeline"] = [c for c in s["scenes"][2]["timeline"] if c.get("target") != "memory"]
    assert rules(s, manifest) == ["unused_photo"]

    s = copy.deepcopy(script)
    s["scenes"][2]["timeline"] = [c for c in s["scenes"][2]["timeline"] if c.get("target") != "memory"]
    assert rules(s, manifest) == ["never_revealed"]          # hidden until a reveal that never comes

    s = copy.deepcopy(script)
    s["scenes"][2]["timeline"].insert(3, {"at": "tap:cups", "do": "play", "target": "memory", "animation": "reveal"})
    assert rules(s, manifest) == ["two_animations_at_once"]  # the second would replace the first

    m = copy.deepcopy(manifest)
    m["photos"]["p1"]["caption"] = "photos.nope"
    assert "unknown_text" in rules(script, m)


def test_photo_files_and_ids_are_strict():
    m = copy.deepcopy(MANIFEST)
    m["photos"] = {"p1": {"file": "../secret.jpg", "width": 1, "height": 1}}
    with pytest.raises(ValidationError):
        Manifest.model_validate(m)
    m["photos"] = {"kavya": {"file": "media/p1.jpg", "width": 1, "height": 1}}
    with pytest.raises(ValidationError):
        Manifest.model_validate(m)


def test_styles_are_named_and_later_ones_use_their_familys_components():
    """M5 slice 3: an unknown look is refused; "watercolour" can use pastel components and "paper_cut" toon ones."""
    import copy
    import pydantic
    from yaadein.core import styles
    bad = copy.deepcopy(SCRIPT)
    bad["theme"]["style"] = "photoreal"
    with pytest.raises(pydantic.ValidationError, match="style must be one of"):
        Script.model_validate(bad)
    assert styles.supports(["low_poly", "toon", "pastel"], "watercolour")
    assert styles.supports(["toon"], "paper_cut") and not styles.supports(["pastel"], "paper_cut")
    assert styles.supports([], "paper_cut") and not styles.supports(["low_poly"], "toon")
    for name in styles.NAMES:
        ok = copy.deepcopy(SCRIPT)
        ok["theme"]["style"] = name
        assert "style_mismatch" not in rules(ok), name          # the whole seed kit works in every look
