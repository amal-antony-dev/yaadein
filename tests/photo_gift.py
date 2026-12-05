"""The hand-built gift with two of the sender's photos added (M5), for tests: a polaroid with its caption on the
train table (it lifts when the snack is tapped), and a hidden photo card on the balcony table that rises into view when the cups
clink.
The photos are made-up landscapes drawn in code (no people). FICTIONAL data only."""

import copy
import json
from pathlib import Path

from yaadein.builder.verifier.component_test import sample_photo

GIFT = Path(__file__).parents[1] / "library" / "gifts" / "chennai-mail"
CAPTION = "The pier at sunset"


def script_and_manifest() -> tuple[dict, dict]:
    script = json.loads((GIFT / "scene.json").read_text())
    manifest = json.loads((GIFT / "manifest.json").read_text())
    train, balcony = script["scenes"][0], script["scenes"][2]
    train["props"].append({"id": "print", "use": "kit:prop/polaroid@1", "at": "seat_left.table",
                           "params": {"photo": "p1", "tilt": "right"}})
    train["timeline"].insert(4, {"at": "tap:snack", "do": "play", "target": "print", "animation": "lift"})
    balcony["props"].append({"id": "memory", "use": "kit:prop/floating_photo@1", "at": "table.center",
                             "params": {"photo": "p2", "hidden_until_reveal": True}})
    balcony["timeline"].insert(3, {"at": "tap:cups", "do": "play", "target": "memory", "animation": "rise"})
    manifest = copy.deepcopy(manifest)
    manifest["editables"]["photos.p1"] = {"value": CAPTION, "kind": "short-text", "max_chars": 80, "max_lines": 2,
                                          "source": "caption"}
    manifest["photos"] = {"p1": {"file": "media/p1.jpg", "width": 640, "height": 480, "caption": "photos.p1"},
                          "p2": {"file": "media/p2.jpg", "width": 480, "height": 640, "caption": None}}
    return script, manifest


def write(folder: Path) -> Path:
    script, manifest = script_and_manifest()
    (folder / "media").mkdir(parents=True, exist_ok=True)
    (folder / "scene.json").write_text(json.dumps(script))
    (folder / "manifest.json").write_text(json.dumps(manifest))
    for photo in manifest["photos"].values():
        (folder / photo["file"]).write_bytes(sample_photo((photo["width"], photo["height"])))
    return folder
