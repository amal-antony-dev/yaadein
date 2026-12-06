"""The verifier's play-through in a real headless browser: the hand-built gift plays clean on a phone and a laptop;
the same gift with its first camera move pointed away from the packet is caught. Needs the player's npm packages."""

import asyncio
import json
import shutil
import subprocess

import pytest

from test_player_playthrough import GIFT, PLAYER
from yaadein.builder.verifier import playthrough as PT
from yaadein.builder.verifier.playthrough import play

pytestmark = pytest.mark.skipif(not (PLAYER / "node_modules").exists(), reason="player npm packages not installed")


@pytest.fixture(scope="module")
def dist():
    subprocess.run(["npm", "run", "build"], cwd=PLAYER, check=True, capture_output=True)
    return PLAYER / "dist"


def test_the_hand_built_gift_plays_clean(dist, tmp_path):
    r = asyncio.run(play(GIFT, dist, tmp_path / "screens"))
    assert r.findings == [], r.findings
    assert len(r.screenshots) == 2 * (len(json.loads((GIFT / "scene.json").read_text())["scenes"]) + 1)
    assert r.framing["phone/train/snack"]["seen"] >= 6
    assert 0 < r.loaded["phone"] < PT.MAX_BYTES, r.loaded                  # the whole gift, within budget
    print("loaded", r.loaded)


def test_a_camera_pointed_away_is_caught(dist, tmp_path):
    gift = tmp_path / "gift"
    shutil.copytree(GIFT, gift)
    script = json.loads((gift / "scene.json").read_text())
    script["scenes"] = script["scenes"][:1]
    cam = next(c for c in script["scenes"][0]["timeline"] if c["do"] == "camera")
    cam["from"], cam["to"] = "seat_left.view", "aisle"     # ends looking down the aisle, away from the table
    (gift / "scene.json").write_text(json.dumps(script))
    r = asyncio.run(play(gift, dist, tmp_path / "screens", ("laptop",)))
    rules = {f.rule for f in r.findings if f.path.split(":")[0] == "train"}
    assert "out_of_frame" in rules and rules & PT.BLOCKING, r.findings   # and its hint can't be reached


def test_a_gift_with_photos_plays_clean_on_phone_and_laptop(dist, tmp_path):
    """M5: the photos load from the gift's media/ folder, the photo props are framed and react, nothing else breaks,
    and the gift stays within the load budget. Screenshots kept in var/screens/photos/gift/ to look at."""
    import photo_gift
    gift = photo_gift.write(tmp_path / "gift")
    r = asyncio.run(play(gift, dist, tmp_path / "screens"))
    keep = PLAYER.parent / "var" / "screens" / "photos" / "gift"
    keep.mkdir(parents=True, exist_ok=True)
    for shot in r.screenshots:
        shutil.copy(shot, keep / shot.name)
    assert r.findings == [], r.findings
    assert 0 < r.loaded["phone"] < PT.MAX_BYTES, r.loaded


@pytest.mark.parametrize("style", ["low_poly", "toon", "pastel", "watercolour", "paper_cut"])
def test_the_gift_plays_clean_in_every_look(dist, tmp_path, style):
    """M5 slice 3: the photo gift in each look plays clean, the player applied that look (outlines where it has
    them). Screenshots kept in var/screens/styles/<style>/ to look at."""
    import photo_gift
    from yaadein.core.styles import STYLES
    gift = photo_gift.write(tmp_path / "gift")
    script = json.loads((gift / "scene.json").read_text())
    script["theme"]["style"] = style
    script["theme"]["font"] = STYLES[style].fonts[0]
    (gift / "scene.json").write_text(json.dumps(script))
    r = asyncio.run(play(gift, dist, tmp_path / "screens", ("laptop", "phone")))
    keep = PLAYER.parent / "var" / "screens" / "styles" / style
    keep.mkdir(parents=True, exist_ok=True)
    for shot in r.screenshots:
        shutil.copy(shot, keep / shot.name)
    assert r.findings == [], r.findings


def test_a_look_the_player_doesnt_know_is_caught():
    assert [i.rule for i in PT.style_issues("toon", {"applied": "low_poly", "outlines": 0}, "phone")] == ["style_not_applied"]
    assert [i.rule for i in PT.style_issues("toon", {"applied": "toon", "outlines": 0}, "phone")] == ["no_outlines"]
    assert PT.style_issues("pastel", {"applied": "pastel", "outlines": 0}, "phone") == []
