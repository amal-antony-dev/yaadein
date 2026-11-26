"""Sourcing 3D models for the kit from Poly Pizza (https://poly.pizza), under the API terms we agreed to:
CC0 only, attribution recorded for every model (assets.json) and shown in the gift's credits, files downloaded once
and stored in the kit (gifts never load anything from Poly Pizza).

    uv run python -m yaadein.core.polypizza search "potted plant" [--max-tris 3000]
    uv run python -m yaadein.core.polypizza fetch <model-id> <component-folder> <name> "<what it is>"

`fetch` downloads the GLB, compresses it (gltf-transform: meshopt, no texture re-encoding), writes
<component-folder>/models/<name>.glb and adds or replaces its record in <component-folder>/assets.json.
Only used by people (and later the asset sourcer) at kit-building time, never at gift runtime.
"""

import argparse
import json
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from yaadein.core.config import ROOT, settings

API = "https://api.poly.pizza/v1.1"
PLAYER = ROOT / "player"
CC0 = "CC0 1.0"
MAX_TRIS = 3000          # a prop or dressing item; phones draw a whole scene in ~50-100k
MAX_KB = 400             # after compression


class Refused(Exception):
    """The model doesn't meet the rules (licence, animation, size)."""


def _key() -> str:
    key = settings().polypizza_key
    if not key:
        raise SystemExit("POLYPIZZA_KEY is not set in .env")
    return key


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"x-auth-token": _key(), "User-Agent": "yaadein-kit/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def search(query: str, limit: int = 30, max_tris: int = MAX_TRIS) -> list[dict]:
    """Models that pass the rules (CC0, static, under max_tris), smallest first."""
    data = json.loads(_get(f"{API}/search/{urllib.parse.quote(query)}?Limit={limit}"))
    ok = [m for m in data["results"] if m.get("Licence") == CC0 and not m.get("Animated") and m["Tri Count"] <= max_tris]
    return sorted(ok, key=lambda m: m["Tri Count"])


def model(model_id: str) -> dict:
    return json.loads(_get(f"{API}/model/{urllib.parse.quote(model_id)}"))


def check(m: dict, max_tris: int = MAX_TRIS) -> None:
    if m.get("Licence") != CC0:
        raise Refused(f"licence is {m.get('Licence')!r}; only {CC0} is allowed in the kit")
    if m.get("Animated"):
        raise Refused("animated models aren't used (kit components animate in code)")
    if m["Tri Count"] > max_tris:
        raise Refused(f"{m['Tri Count']} triangles (limit {max_tris})")


def record(m: dict, file: str, what: str, kb: int) -> dict:
    return {
        "file": file,
        "what": what,
        "title": m["Title"],
        "author": m["Creator"]["Username"],
        "licence": CC0,
        "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "source": f"https://poly.pizza/m/{m['ID']}",
        "via": "Poly Pizza (https://poly.pizza)",
        "downloaded": date.today().isoformat(),
        "triangles": m["Tri Count"],
        "kb": kb,
    }


def compress(src: Path, dest: Path) -> None:
    dest = dest.resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["npx", "gltf-transform", "optimize", str(src.resolve()), str(dest), "--compress", "meshopt",
                        "--texture-compress", "false", "--simplify", "false"], cwd=PLAYER, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"gltf-transform failed: {r.stderr.strip() or r.stdout.strip()}")


def fetch(model_id: str, folder: Path, name: str, what: str, max_tris: int = MAX_TRIS) -> dict:
    m = model(model_id)
    check(m, max_tris)
    rel = f"models/{name}.glb"
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "raw.glb"
        raw.write_bytes(_get(m["Download"]))
        compress(raw, folder / rel)
    kb = round((folder / rel).stat().st_size / 1024)
    if kb > MAX_KB:
        (folder / rel).unlink()
        raise Refused(f"{kb} KB after compression (limit {MAX_KB})")
    assets_file = folder / "assets.json"
    records = json.loads(assets_file.read_text()) if assets_file.exists() else []
    rec = record(m, rel, what, kb)
    records = [r for r in records if r["file"] != rel] + [rec]
    assets_file.write_text(json.dumps(records, indent=2, ensure_ascii=False) + "\n")
    return rec


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="polypizza")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--max-tris", type=int, default=MAX_TRIS)
    f = sub.add_parser("fetch")
    f.add_argument("model_id")
    f.add_argument("folder", type=Path)
    f.add_argument("name")
    f.add_argument("what")
    f.add_argument("--max-tris", type=int, default=MAX_TRIS)
    a = ap.parse_args(argv)
    if a.cmd == "search":
        for m in search(a.query, max_tris=a.max_tris):
            print(f"{m['ID']:<14} {m['Tri Count']:>6} tris  {m['Creator']['Username']:<20} {m['Title']}  {m['Thumbnail']}")
    else:
        try:
            print(json.dumps(fetch(a.model_id, a.folder, a.name, a.what, a.max_tris), indent=2))
        except Refused as e:
            sys.exit(f"refused: {e}")


if __name__ == "__main__":
    main()
