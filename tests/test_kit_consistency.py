"""Each kit component's code (index.tsx) must match its description (component.json), and use only approved imports.
The description is what the validator, the matcher and the Director rely on, so a drift between the two would let
a valid-looking script render wrong (DESIGN.md §4.3)."""

import json
import re
from pathlib import Path

import pytest

KIT = Path(__file__).parents[1] / "library" / "kit"
APPROVED = {"react", "three", "@react-three/fiber", "@react-three/drei", "@yaadein/runtime"}
WITH_CODE = sorted(p.parent for p in KIT.glob("*/*/*/index.tsx"))


def ids(paths):
    return ["/".join(p.parts[-3:]) for p in paths]


@pytest.mark.parametrize("folder", WITH_CODE, ids=ids(WITH_CODE))
def test_code_matches_its_description(folder: Path):
    meta = json.loads((folder / "component.json").read_text())
    code = (folder / "index.tsx").read_text()

    registered = set(re.findall(r'<Anchor\s+[^>]*name="([^"]+)"', code))
    declared = set(meta.get("anchors", {}))
    assert registered == declared, f"anchors in code {sorted(registered)} != component.json {sorted(declared)}"

    for key in meta.get("params", {}).get("properties", {}):
        assert re.search(rf"\bparams\.{key}\b|\b{key}\??\s*:", code), f"parameter '{key}' is declared but never read"

    for name in meta.get("animations", []):
        assert f'"{name}"' in code, f"animation '{name}' is declared but the code never handles it"

    for spec in re.findall(r'^import\s+(?:[^"\']+\s+from\s+)?["\']([^"\']+)["\']', code, re.M):
        assert spec.startswith(".") or spec in APPROVED, f"import '{spec}' isn't approved for kit components"

    assert re.search(r"^export default ", code, re.M), "a component needs a default export"


def test_every_component_with_assets_records_their_licence():
    for folder in KIT.glob("*/*/*"):
        files = [p for p in folder.rglob("*") if p.is_file() and p.suffix in {".woff2", ".glb", ".gltf", ".ktx2", ".mp3",
                                                                                ".ogg", ".png", ".jpg", ".webp"}]
        if not files:
            continue
        records = {r["file"]: r for r in json.loads((folder / "assets.json").read_text())}
        for f in files:
            rel = str(f.relative_to(folder))
            assert rel in records, f"{folder.name}: {rel} has no licence record in assets.json"
            assert records[rel].get("licence") and records[rel].get("source"), f"{rel}: licence and source required"
