"""The curator (M4): components the Authors built, proposed for the shared kit; we approve each one.

    uv run python -m yaadein.curator propose            find candidates, check them, record proposals
    uv run python -m yaadein.curator list               pending proposals
    uv run python -m yaadein.curator show <id>          card, checks, closest kit component, screenshot paths
    uv run python -m yaadein.curator approve <id> [--name NAME] [--version-of kit:<kind>/<name>]
    uv run python -m yaadein.curator reject <id> [reason]
    uv run python -m yaadein.curator stable             candidates with enough verified uses
    uv run python -m yaadein.curator promote <ref>      a candidate becomes stable
    uv run python -m yaadein.curator prune              components worth retiring, and why
    uv run python -m yaadein.curator deprecate <ref>    retire one (gifts that use it keep working)

**Candidates:** Author attempts that passed with a judge score of at least MIN_SCORE; per component name, the best
one (highest score, then a gift that passed verification, then the latest).
**Checks** (findings for the reviewer, not automatic rejections):
- personal content: the names of the people in the gift it was built for, anywhere in its code or description;
  string literals long enough to be a message;
- near-duplicates: the closest kit component of the same kind (dense similarity); above SIMILAR it is probably
  a new version of that one, or not needed;
- whether it was used in a gift that passed verification (stable later needs verified uses).
**Approving** writes `library/kit/<kind>/<name>/<version>/` (component.json with status "candidate", index.tsx),
syncs it into kit_components and resets the search index: from then on the Matcher can offer it. It shows up as a
normal git change, committed by us.
"""

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from yaadein import retrieval
from yaadein.builder import author as A
from yaadein.core import kit, storage
from yaadein.core.config import ROOT
from yaadein.core.db import pool as db
from yaadein.core.db.repo import Q
from yaadein.core.schemas.scene import KitComponent

KIT = ROOT / "library" / "kit"
MIN_SCORE = 4
SIMILAR = 0.86            # dense cosine: above this, the closest kit component may be the same thing
LONG_STRING = 40          # a string literal this long could be a message, not a label
NAME = re.compile(r"^[a-z][a-z0-9_]{1,40}$")


class CuratorError(Exception):
    pass


@dataclass
class Finding:
    rule: str
    message: str


def clean_name(name: str) -> str:
    """A kit name from a gift component's name: no 'low_poly_' prefix or '_prop'/'_fx' suffix (style and kind are
    metadata, not names)."""
    n = re.sub(r"^(low_poly_|lowpoly_)", "", name)
    n = re.sub(r"_(prop|fx|effect|component)$", "", n)
    return n or name


def rebuilt(row) -> tuple[KitComponent, str]:
    """The component an attempt produced, as kit metadata (version filled in on approval) and its code."""
    out = A.AuthorOut.model_validate({**row["meta"], "code": row["code"]})
    return A.component(row["component"], row["kind"], f"draft{row['attempt']}", out), row["code"]


def personal_findings(code: str, description: str, names: list[str]) -> list[Finding]:
    text = f"{description}\n{code}".lower()
    out = [Finding("personal_name", f"mentions '{n}', a person in the gift it was built for")
           for n in names if n and re.search(rf"(?<!\w){re.escape(n.lower())}(?!\w)", text)]
    for s in re.findall(r"""["'`]([^"'`\n]{%d,})["'`]""" % LONG_STRING, code):
        if " " in s.strip():
            out.append(Finding("long_text", f"a long text in the code (a message?): \"{s[:80]}\""))
    return out


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = sum(x * x for x in a) ** 0.5, sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


async def _names_for(build_id: int | None) -> list[str]:
    if build_id is None:
        return []
    g = await db.fetchrow("SELECT g.sender_name, g.recipient_name, g.nickname FROM builds b JOIN gifts g ON g.id = b.gift_id "
                          "WHERE b.id = $1", build_id)
    return [v for v in (g or {}).values() if v] if g else []


async def _verified(build_id: int | None) -> bool:
    if build_id is None:
        return False
    st = await db.fetchval("SELECT state FROM builds WHERE id = $1", build_id)
    return bool(st and (st.get("report") or {}).get("ok"))


async def propose(models: retrieval.Embedders | None = None) -> list[int]:
    """Record a pending proposal for every new candidate. Returns the new proposal ids."""
    models = models or retrieval.local_models()
    rows = await db.fetch(Q.curator_candidates, MIN_SCORE)
    best: dict[str, dict] = {}
    for r in rows:
        key = clean_name(r["component"])
        rank = ((r["judge"] or {}).get("score", 0), await _verified(r["build_id"]), r["id"])
        if key not in best or rank > best[key]["rank"]:
            best[key] = {"row": r, "rank": rank}
    kit_rows = await db.fetch(Q.list_kit_index)
    vectors = {}                                       # this round's candidates, to spot look-alikes among them
    for name, b in best.items():
        comp, _ = rebuilt(b["row"])
        (vectors[name],) = models.dense([retrieval.card(comp)])
    new = []
    for name, b in sorted(best.items()):
        r = b["row"]
        if await db.fetchval(Q.proposal_for_component, name, r["kind"]):
            continue                                   # already proposed (or decided) under this name
        comp, code = rebuilt(r)
        text = retrieval.card(comp)
        (vec,) = models.dense([text])
        same_kind = [(k["ref"], _cosine(vec, list(k["dense"]))) for k in kit_rows if k["kind"] == r["kind"]]
        similar, sim = max(same_kind, key=lambda x: x[1], default=(None, 0.0))
        checks = personal_findings(code, comp.description, await _names_for(r["build_id"]))
        if sim >= SIMILAR:
            checks.append(Finding("similar", f"close to {similar} ({sim:.2f}): a new version of it, or not needed?"))
        twins = sorted(o for o, v in vectors.items() if o != name and best[o]["row"]["kind"] == r["kind"]
                       and _cosine(vectors[name], v) >= SIMILAR)
        if twins:
            checks.append(Finding("similar_proposal", f"looks like {', '.join(twins)} (also proposed): keep one"))
        if not b["rank"][1]:
            checks.append(Finding("unverified", "not yet used in a gift that passed verification"))
        pid = await db.fetchval(Q.insert_proposal, r["id"], name, r["kind"], text,
                                [c.__dict__ for c in checks], similar, sim)
        new.append(pid)
    return new


async def approve(pid: int, name: str | None = None, version_of: str | None = None,
                  models: retrieval.Embedders | None = None) -> str:
    """Write the component into library/kit as a candidate, sync it, reset the index. Returns its ref."""
    p = await db.fetchrow(Q.get_proposal, pid)
    if p is None or p["status"] != "pending":
        raise CuratorError(f"proposal {pid} isn't pending")
    row = await db.fetchrow("SELECT * FROM author_attempts WHERE id = $1", p["attempt_id"])
    comp, code = rebuilt(row)
    if version_of:
        base = next((c for c in kit.catalogue().values() if c.id == version_of), None)
        if base is None or base.kind != p["kind"]:
            raise CuratorError(f"{version_of} isn't a {p['kind']} in the kit")
        kid = version_of
        version = 1 + max(int(c.version) for c in kit.catalogue().values() if c.id == kid and str(c.version).isdigit())
    else:
        name = name or p["name"]
        if not NAME.match(name):
            raise CuratorError(f"'{name}' isn't a kit name (lowercase_with_underscores)")
        kid, version = f"kit:{p['kind']}/{name}", 1
        if any(c.id == kid for c in kit.catalogue().values()):
            raise CuratorError(f"{kid} already exists: give another --name, or --version-of {kid}")
    final = comp.model_copy(update={"id": kid, "version": version, "status": "candidate"})
    folder = KIT / p["kind"] / kid.split("/", 1)[1] / str(version)
    folder.mkdir(parents=True)
    try:
        (folder / "component.json").write_text(kit.dump(final) + "\n")
        (folder / "index.tsx").write_text(_header(final, row) + code)
        assets = (row["meta"] or {}).get("assets") or {}
        if assets.get("key") and storage.local_path(assets["key"]).is_dir():   # sourced models and their credits
            shutil.copytree(storage.local_path(assets["key"]), folder, dirs_exist_ok=True)
        kit.catalogue.cache_clear()
        kit.load_dir(KIT)                              # the kit still loads (fails loudly if not)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    await retrieval.sync_seed(models)
    await db.execute(Q.set_kit_source, final.ref, {"from": f"author_attempt:{row['id']}", "proposal": pid,
                                                   "judge_score": (row["judge"] or {}).get("score")})
    await db.execute(Q.decide_proposal, pid, "approved", final.ref, None)
    retrieval.reset()
    return final.ref


def _header(c: KitComponent, row) -> str:
    return (f"// {c.ref}: {c.description}\n// Built by an Author (author_attempts {row['id']}, judge "
            f"{(row['judge'] or {}).get('score')}/5), approved into the kit by the curator.\n")


STABLE_USES = 3          # verified gifts a candidate must have been used in before it may become stable


async def stable_ready() -> list:
    """Candidates used in enough verified gifts to become stable (we approve each: promote)."""
    return await db.fetch(Q.stable_ready, STABLE_USES)


async def promote(ref: str, models: retrieval.Embedders | None = None) -> None:
    """A candidate becomes stable: its component.json says so, and the kit table follows."""
    c = kit.catalogue().get(ref)
    if c is None or c.status != "candidate":
        raise CuratorError(f"{ref} isn't a candidate in the kit")
    row = await db.fetchrow("SELECT verified_uses FROM kit_components WHERE ref = $1", ref)
    if row is None or row["verified_uses"] < STABLE_USES:
        raise CuratorError(f"{ref} has {row['verified_uses'] if row else 0} verified uses; {STABLE_USES} are needed")
    kind, name = c.id.split(":", 1)[1].split("/")
    path = KIT / kind / name / str(c.version) / "component.json"
    path.write_text(kit.dump(c.model_copy(update={"status": "stable"})) + "\n")
    kit.catalogue.cache_clear()
    await retrieval.sync_seed(models)
    retrieval.reset()


NEVER_CHOSEN = 20       # shown in this many searches and never chosen: probably not useful
CONTRADICTED = 3        # contradicted at least this often, and more often than verified


async def prune_candidates() -> list[tuple[str, str]]:
    """Kit components worth retiring, with the reason. We decide each (deprecate)."""
    rows = {r["ref"]: r for r in await db.fetch(
        "SELECT ref, id, version, status, shown, chosen, contradicted, verified_uses FROM kit_components "
        "WHERE status IN ('candidate', 'stable')")}
    out = []
    for ref, r in sorted(rows.items()):
        if r["shown"] >= NEVER_CHOSEN and r["chosen"] == 0:
            out.append((ref, f"shown in {r['shown']} searches, never chosen"))
        elif r["contradicted"] >= CONTRADICTED and r["contradicted"] > r["verified_uses"]:
            out.append((ref, f"contradicted {r['contradicted']} times, verified {r['verified_uses']}"))
        else:
            newer = [x for x in rows.values() if x["id"] == r["id"] and x["status"] == "stable"
                     and str(x["version"]).isdigit() and str(r["version"]).isdigit() and int(x["version"]) > int(r["version"])]
            if newer:
                out.append((ref, f"superseded by {newer[0]['ref']}"))
    return out


async def deprecate(ref: str, models: retrieval.Embedders | None = None) -> None:
    """Retire a kit component: retrieval stops offering it; gifts that use it keep working (they pin it)."""
    c = kit.catalogue().get(ref)
    if c is None or c.status not in ("candidate", "stable"):
        raise CuratorError(f"{ref} isn't a candidate or stable component in the kit")
    kind, name = c.id.split(":", 1)[1].split("/")
    path = KIT / kind / name / str(c.version) / "component.json"
    path.write_text(kit.dump(c.model_copy(update={"status": "deprecated"})) + "\n")
    kit.catalogue.cache_clear()
    await retrieval.sync_seed(models)
    retrieval.reset()


async def reject(pid: int, reason: str | None = None) -> None:
    if await db.fetchval(Q.decide_proposal, pid, "rejected", None, reason) is None:
        raise CuratorError(f"proposal {pid} isn't pending")


def screenshots(row) -> list[Path]:
    return [storage.local_path(k) for k in row["screenshots"]]


def dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False, indent=1)
