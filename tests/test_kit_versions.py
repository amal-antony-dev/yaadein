"""Kit versions: a newer STABLE version supersedes the old one for new gifts (search, the matcher's fallback, the
script's lists); gifts that pinned the old one keep it. A newer candidate supersedes nothing (not proven yet)."""

from yaadein.builder import match as M
from yaadein.core import kit


def test_a_newer_stable_version_supersedes_the_old_one():
    assert kit.superseded("kit:env/train_interior@1") and not kit.superseded("kit:env/train_interior@2")
    assert kit.superseded("kit:fx/petals@1") and not kit.superseded("kit:fx/petals@2")
    assert not kit.superseded("kit:prop/snack_packet@1")               # @2 is only a candidate
    refs = [c.ref for c in M.find_kit_candidates("env")]
    assert "kit:env/train_interior@2" in refs and "kit:env/train_interior@1" not in refs
    assert kit.catalogue()["kit:env/train_interior@1"].status == "deprecated"   # retired, still there for pinned gifts


def test_the_train_window_glass_is_a_point_from_version_2():
    cat = kit.catalogue()
    assert cat["kit:env/train_interior@1"].anchors["window.glass"].kind == "surface"
    assert cat["kit:env/train_interior@2"].anchors["window.glass"].kind == "point"
