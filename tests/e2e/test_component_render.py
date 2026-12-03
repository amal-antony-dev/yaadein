"""The Author's component test in a real headless browser (no models): kit effects pass the effect test (a dark
studio, baseline vs with-effect over the whole frame), an effect that draws nothing is invisible, one that whites
out the screen washes out; a kit prop passes the prop test. Needs the player's npm packages."""

import asyncio
import json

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
    return player_build.build(tmp_path_factory.mktemp("dist") / "dist", kit)


def _run(tmp_path, dist, ref, kind, name, animations=(), footprint=None):
    script, manifest = CT.test_gift(ref, kind, name, {}, list(animations), footprint, "low_poly")
    gift = CT.write_gift(tmp_path / "gift", script, manifest)
    return asyncio.run(CT.render(gift, dist, tmp_path / "shots", kind, name, bool(animations)))


@pytest.mark.parametrize("ref", ["kit:fx/fireflies@1", "kit:fx/glow_grow@1", "kit:fx/petals@1", "kit:fx/dust_motes@1"])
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
