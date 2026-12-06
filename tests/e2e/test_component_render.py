"""The Author's component test in a real headless browser (no models): kit effects pass the effect test (a dark
studio, baseline vs with-effect over the whole frame), an effect that draws nothing is invisible, one that whites
out the screen washes out; a kit prop passes the prop test. Needs the player's npm packages."""

import asyncio
import json
from pathlib import Path

import pytest

from test_player_playthrough import PLAYER
from yaadein.builder import player_build
from yaadein.builder.verifier import component_test as CT

pytestmark = pytest.mark.skipif(not (PLAYER / "node_modules").exists(), reason="player npm packages not installed")

NOTHING = 'import type { FxProps } from "@yaadein/runtime";\nexport default function Nothing(_: FxProps) { return null; }\n'
WHITEOUT = '''import type { FxProps } from "@yaadein/runtime";
export default function Whiteout(_: FxProps) {
  return <mesh position={[0, 1.2, 1.2]}><planeGeometry args={[30, 30]} /><meshBasicMaterial color="#ffffff" /></mesh>;
}
'''


BURIED = '''import { Anchor, StyledMaterial, type EnvProps } from "@yaadein/runtime";
export default function Buried(_: EnvProps) {
  return (
    <group>
      <mesh rotation-x={-Math.PI / 2}><planeGeometry args={[8, 8]} /><StyledMaterial role="floor" /></mesh>
      <mesh position={[0, 0.5, 0]}><boxGeometry args={[1.2, 1, 1.2]} /><StyledMaterial role="wood" /></mesh>
      <Anchor name="start" position={[0, 1.6, 3]} />
      <Anchor name="table" position={[0, 0.2, 0]} />
    </group>
  );
}
'''
UNREGISTERED = BURIED.replace('<Anchor name="table" position={[0, 0.2, 0]} />', "")


def _env(folder, name, code, table_at=None):
    d = folder / "env" / name / "draft1"
    d.mkdir(parents=True)
    (d / "component.json").write_text(json.dumps({
        "id": f"gift:env/{name}", "version": "draft1", "kind": "env", "description": "test", "status": "draft",
        "anchors": {"start": {"kind": "viewpoint"}, "table": {"kind": "surface", "size": [1, 1], "holds": 1}}}))
    (d / "index.tsx").write_text(code)


def _fx(folder, name, code):
    d = folder / "fx" / name / "draft1"
    d.mkdir(parents=True)
    (d / "component.json").write_text(json.dumps({"id": f"gift:fx/{name}", "version": "draft1", "kind": "fx",
                                                   "description": "test", "status": "draft"}))
    (d / "index.tsx").write_text(code)


@pytest.fixture(scope="module")
def dist(tmp_path_factory):
    kit = tmp_path_factory.mktemp("giftkit")
    _fx(kit, "nothing", NOTHING)
    _fx(kit, "whiteout", WHITEOUT)
    _env(kit, "buried", BURIED)
    _env(kit, "unregistered", UNREGISTERED)
    return player_build.build(tmp_path_factory.mktemp("dist") / "dist", kit)


def _run(tmp_path, dist, ref, kind, name, animations=(), footprint=None, anchors=None):
    script, manifest = CT.test_gift(ref, kind, name, {}, list(animations), footprint, "low_poly", anchors)
    gift = CT.write_gift(tmp_path / "gift", script, manifest)
    surfaces = [n for n, a in (anchors or {}).items() if a["kind"] == "surface"][:CT.MAX_SURFACES]
    return asyncio.run(CT.render(gift, dist, tmp_path / "shots", kind, name, bool(animations), surfaces))


ENV_ANCHORS = {"start": {"kind": "viewpoint"}, "table": {"kind": "surface", "size": [1, 1], "holds": 1}}


@pytest.mark.parametrize("ref", [
    pytest.param("kit:env/train_interior@1", marks=pytest.mark.xfail(strict=True, reason=(
        "a real kit flaw the test found: window.glass is declared a surface but is only fit for text (a prop on the "
        "glass isn't visible); kit versions are immutable, so it's for train_interior@2 to make it a point"))),
    "kit:env/train_interior@2", "kit:env/quiet_corridor@1", "kit:env/balcony@1", "kit:env/cliff_viewpoint@1"])
def test_hand_built_kit_environments_pass(tmp_path, dist, ref):
    from yaadein.core import kit
    anchors = {n: a.model_dump() for n, a in kit.catalogue()[ref].anchors.items()}
    r = _run(tmp_path, dist, ref, "env", "place", anchors=anchors)
    assert r.findings == [], r.findings


@pytest.mark.parametrize("ref, rule", [("gift:env/buried@draft1", "surface_unusable"),
                                       ("gift:env/unregistered@draft1", "anchor_unregistered")])
def test_broken_environments_are_named(tmp_path, dist, ref, rule):
    assert [f.rule for f in _run(tmp_path, dist, ref, "env", "place", anchors=ENV_ANCHORS).findings] == [rule]


@pytest.mark.parametrize("ref", ["kit:fx/fireflies@1", "kit:fx/glow_grow@1", "kit:fx/petals@1", "kit:fx/petals@2", "kit:fx/dust_motes@1"])
def test_kit_effects_pass(tmp_path, dist, ref):
    r = _run(tmp_path, dist, ref, "fx", "effect")
    assert r.findings == [], r.findings


@pytest.mark.parametrize("ref, rule", [("gift:fx/nothing@draft1", "no_visible_change"),
                                       ("gift:fx/whiteout@draft1", "washes_out")])
def test_bad_effects_are_named(tmp_path, dist, ref, rule):
    assert [f.rule for f in _run(tmp_path, dist, ref, "fx", "effect").findings] == [rule]


@pytest.mark.parametrize("ref, anim, footprint", [("kit:prop/snack_packet@1", "open", [0.15, 0.1]),
                                                  ("kit:prop/coffee_tumblers@1", "clink", [0.25, 0.15]),
                                                  ("kit:prop/desk_lamp@1", "brighten", [0.2, 0.2])])
def test_hand_built_kit_props_pass(tmp_path, dist, ref, anim, footprint):
    """The calibration set: our own props, whose small animations (a flap, a clink) must count as visible."""
    r = _run(tmp_path, dist, ref, "prop", "item", [anim], footprint)
    assert r.findings == [], r.findings


def test_a_prop_that_never_moves_is_named(tmp_path, dist):
    r = _run(tmp_path, dist, "kit:prop/snack_packet@1", "prop", "item", ["no_such_animation"], [0.15, 0.1])
    assert [f.rule for f in r.findings] == ["no_visible_change"]


SHOTS = Path(__file__).parents[2] / "var" / "screens" / "photos"


@pytest.mark.parametrize("ref, anim, footprint, params", [
    ("kit:prop/photo_frame@1", "glow", [0.22, 0.14], {}),
    ("kit:prop/photo_frame@1", "reveal", [0.22, 0.14], {"hidden_until_reveal": True}),
    ("kit:prop/polaroid@1", "lift", [0.16, 0.12], {}),
    ("kit:prop/polaroid@1", "reveal", [0.16, 0.12], {"hidden_until_reveal": True}),
    ("kit:prop/floating_photo@1", "rise", [0.2, 0.16], {})])
def test_photo_props_show_the_sample_photo_and_move(tmp_path, dist, ref, anim, footprint, params):
    """The photo components with a made-up photo: drawn, framed, and their animation visibly changes the picture.
    The shots are kept in var/screens/photos/ for a person to look at."""
    script, manifest = CT.test_gift(ref, "prop", "item", params, [anim], footprint, "low_poly")
    assert script["scenes"][0]["props"][0]["params"]["photo"] == "p1" and "p1" in manifest["photos"]
    gift = CT.write_gift(tmp_path / "gift", script, manifest)
    assert (gift / "media" / "p1.jpg").is_file()
    r = asyncio.run(CT.render(gift, dist, tmp_path / "shots", "prop", "item", True))
    SHOTS.mkdir(parents=True, exist_ok=True)
    tag = f"{ref.split('/')[1].split('@')[0]}-{anim}"
    for shot, name in ((r.before, "before"), (r.after, "after")):
        if shot and shot.exists():
            (SHOTS / f"{tag}-{name}.png").write_bytes(shot.read_bytes())
    assert r.findings == [], r.findings
