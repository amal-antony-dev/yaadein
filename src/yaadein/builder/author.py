"""The Author (M3b): builds a missing component from its component brief, in the build_components step.

For each brief (props and effects; environments stay by hand for now), at most MAX_ATTEMPTS attempts:
1. a model writes the component: index.tsx plus its metadata (params, footprint, animations), against the kit's
   contract, with a kit component of the same kind as a worked example (or the base component, for "almost");
2. code checks it: allowed imports only, nothing loaded from anywhere, no forbidden APIs, its size, the brief's
   parameters and animations declared and used;
3. it is compiled into the player (an isolated build) and rendered in the test studio (verifier/component_test):
   drawn, the right size for its footprint, its animation or effect visible, no errors;
4. a vision model judges the screenshots against the brief (advisory when no vision model is available);
then the next attempt gets the previous code and exactly what went wrong.

A passing attempt becomes gift:<kind>/<name>@draft<n> in the build's own components (player_build.components_dir).
None passing: the component falls back to "by_hand" and the build pauses as in M3a. EVERY attempt is recorded in
author_attempts (training-ready: brief, code, checks, screenshots, verdict, pass/fail and why), failures included.
Models are tried in order of availability (the "author" and "judge" roles of the model table, core/models.py).
"""

import asyncio
import json
import logging
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from yaadein.builder import player_build, sourcer
from yaadein.builder.orchestrator import Made, StepContext, run_parallel
from yaadein.builder.state import AgentMessage, ComponentState, Issue
from yaadein.builder.validate import validate
from yaadein.builder.verifier import component_test as CT
from yaadein.core import harness, kit, llm, models, storage
from yaadein.core.config import ROOT
from yaadein.core.db import pool as db
from yaadein.core.prompts import load_prompts
from yaadein.core.schemas.scene import Anchor, KitComponent, Manifest, Script

log = logging.getLogger(__name__)
P = load_prompts(Path(__file__).parent / "prompts" / "author.yaml")
KINDS = ("prop", "fx", "env")
MAX_ATTEMPTS = 4
MAX_CODE = 12_000
MAX_TOKENS = 4500           # Groq: its 8K tokens/minute must hold the prompt and the reply
GEMINI_MAX_TOKENS = 12_000  # Gemini has room: a long component must not be cut off mid-JSON
WAIT = 180.0
STYLES = ["low_poly", "toon", "pastel"]   # what a new component is made for; the later styles reuse these (core/styles.py)
ROLES = "base, floor, wall, accent, text, wood, fabric, metal, glass, plant, light"
# worked examples per kind: effects come in two kinds (played at a target by a cue; scene-wide, around the view)
EXAMPLES = {"prop": ["kit:prop/desk_lamp@1"], "fx": ["kit:fx/glow_grow@1", "kit:fx/fireflies@1"],
            "env": ["kit:env/quiet_corridor@1"]}
ALLOWED_IMPORTS = {"react", "three", "@react-three/fiber", "@react-three/drei", "@yaadein/runtime"}
IMPORT = re.compile(r"""^\s*import\s+(?:type\s+)?(?:([\s\S]*?)\s+from\s+)?["']([^"']+)["']""", re.M)
BANNED = re.compile(r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|localStorage|sessionStorage|indexedDB|"
                    r"importScripts|sendBeacon|eval|require)\s*\(|\bnew\s+Function\b|\bimport\s*\(|document\.cookie|"
                    r"window\.(open|location)|\blocation\.(href|assign|replace)|dangerouslySetInnerHTML")
TYPES = re.compile(r"(?:Prop|Fx|Env)Props<\{[^}]*\}>|\btype\s+\w+\s*=\s*\{[^}]*\}|\binterface\s+\w+\s*\{[^}]*\}")
BANNED_DREI = {"Html", "Text", "Text3D", "useGLTF", "Gltf", "useTexture", "useLoader", "useFBX", "Environment",
               "useEnvironment", "Cloud", "Clouds", "Image", "Svg", "useVideoTexture", "PositionalAudio", "Stage"}


# ---- what the Author returns --------------------------------------------------------------------------------------

class ParamSpec(BaseModel):
    name: str
    type: Literal["choice", "number", "boolean", "text"]
    choices: list[str] = []
    minimum: float | None = None
    maximum: float | None = None
    default: str
    what: str = ""


class AnchorSpec(BaseModel):
    name: str                            # lowercase_with_underscores; "<spot>.view" frames <spot>; "<spot>.<part>" ok
    kind: Literal["surface", "point", "viewpoint"]
    size: list[float] = []               # surfaces: usable [width, depth] in metres
    holds: int = 1                       # surfaces: how many props


class AuthorOut(BaseModel):
    description: str
    params: list[ParamSpec] = []
    footprint: list[float] = []          # props: [width, depth] in metres
    animations: list[str] = []
    anchors: list[AnchorSpec] = []       # environments: every named spot it registers
    shows: list[str] = []                # environments: what the place visibly contains (for matching)
    question: str = ""                   # instead of code, once: a question for the Director about the brief
    code: str = ""


class JudgeVerdict(BaseModel):
    looks_like_brief: bool
    score: int = Field(ge=1, le=5)
    problems: list[str] = []


# ---- metadata, by code ----------------------------------------------------------------------------------------------

def _default(p: ParamSpec):
    if p.type == "boolean":
        return p.default.strip().lower() in ("true", "yes", "1")
    if p.type == "number":
        try:
            return float(p.default)
        except ValueError:
            return p.minimum or 0
    return p.default


def params_schema(params: list[ParamSpec]) -> dict:
    props = {}
    for p in params:
        if p.type == "choice":
            props[p.name] = {"enum": p.choices, "default": p.default}
        elif p.type == "number":
            props[p.name] = {"type": "number", **({"minimum": p.minimum} if p.minimum is not None else {}),
                             **({"maximum": p.maximum} if p.maximum is not None else {}), "default": _default(p)}
        elif p.type == "boolean":
            props[p.name] = {"type": "boolean", "default": _default(p)}
        else:
            props[p.name] = {"type": "string", "maxLength": 40, "default": p.default}
    return {"type": "object", "properties": props, "additionalProperties": False}


def component(name: str, kind: str, version: str, out: AuthorOut) -> KitComponent:
    anchors = {a.name: Anchor(kind=a.kind, size=tuple(a.size[:2]) if a.kind == "surface" and len(a.size) >= 2 else None,
                              holds=max(1, a.holds)) for a in out.anchors} if kind == "env" else {}
    return KitComponent(id=f"gift:{kind}/{name}", version=version, kind=kind, description=out.description,
                        params=params_schema(out.params), anchors=anchors,
                        footprint=tuple(out.footprint[:2]) if kind == "prop" and len(out.footprint) >= 2 else None,
                        animations=out.animations if kind == "prop" else [],
                        shows=out.shows if kind == "env" else [], styles=STYLES, status="draft")


def defaults(out: AuthorOut) -> dict:
    return {p.name: _default(p) for p in out.params}


# ---- code checks ----------------------------------------------------------------------------------------------------

def code_issues(out: AuthorOut, brief, kind: str) -> list[Issue]:
    issues: list[Issue] = []
    add = lambda rule, msg: issues.append(Issue(path=brief.id, rule=rule, message=msg))  # noqa: E731
    code = out.code
    if len(code) > MAX_CODE:
        add("too_long", f"the code is {len(code)} characters; keep it under {MAX_CODE}")
    if not re.search(r"\bexport\s+default\b", code):
        add("no_default_export", "the component must be the file's default export")
    for names, module in IMPORT.findall(code):
        if module not in ALLOWED_IMPORTS:
            add("import", f"'{module}' can't be imported: only {', '.join(sorted(ALLOWED_IMPORTS))}")
        if module == "@react-three/drei":
            used = set(re.findall(r"\b([A-Za-z_]\w*)\b", names))
            for bad in sorted(used & BANNED_DREI):
                add("loads_files", f"drei's {bad} loads files or draws text/HTML; build the look from geometry")
    if m := BANNED.search(code):
        add("forbidden_api", f"'{m.group(0)}' isn't allowed in a component")
    if re.search(r"""["'](https?:)?//""", code):
        add("loads_files", "no URLs: nothing may be loaded from anywhere")
    untyped = TYPES.sub("", code)     # a name only in a type annotation isn't a use (a railing declared wood_type)
    for p in out.params:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", p.name):
            add("param_name", f"parameter '{p.name}' must be lowercase_with_underscores")
        elif not re.search(rf"\b{p.name}\b", untyped):
            add("param_unused", f"the parameter '{p.name}' is declared but the code never reads it")
        if p.type == "choice" and (not p.choices or p.default not in p.choices):
            add("param_choice", f"the choice parameter '{p.name}' needs choices, with its default among them")
    declared = {p.name for p in out.params}
    for name in brief.params:
        if name not in declared:
            add("brief_param", f"the brief needs a parameter '{name}' ({brief.params[name]})")
    if kind == "env":
        issues += env_issues(out, brief)
    if kind == "prop":
        if len(out.footprint) < 2 or not all(0.02 <= v <= 2.5 for v in out.footprint[:2]):
            add("footprint", "a prop needs a footprint [width, depth] in metres, each between 0.02 and 2.5")
        for a in brief.animations:
            if a not in out.animations:
                add("brief_animation", f"the brief needs an animation '{a}'")
        for a in out.animations:
            if f'"{a}"' not in code and f"'{a}'" not in code:
                add("animation_unused", f"the animation '{a}' is declared but the code never plays it "
                                        f"(compare animation?.name with \"{a}\")")
    return issues


ANCHOR_NAME = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)?$")


def env_issues(out: AuthorOut, brief) -> list[Issue]:
    """An environment's spots: declared, registered in the code, usable by props and cameras."""
    issues: list[Issue] = []
    add = lambda rule, msg: issues.append(Issue(path=brief.id, rule=rule, message=msg))  # noqa: E731
    names = [a.name for a in out.anchors]
    for a in out.anchors:
        if not ANCHOR_NAME.match(a.name):
            add("anchor_name", f"'{a.name}' isn't an anchor name (lowercase_with_underscores, optionally '.part')")
        elif not re.search(rf"""name=["'{{`]{re.escape(a.name)}["'}}`]""", out.code):
            add("anchor_unregistered", f"the anchor '{a.name}' is declared but never registered: "
                                       f'<Anchor name="{a.name}" position={{[x, y, z]}} />')
        if a.kind == "surface" and (len(a.size) < 2 or not all(0.1 <= v <= 6 for v in a.size[:2])):
            add("surface_size", f"the surface '{a.name}' needs its usable size [width, depth] in metres (0.1 to 6)")
        if a.name.endswith(".view") and a.name[:-5] not in names:
            add("view_without_spot", f"'{a.name}' frames '{a.name[:-5]}', which isn't an anchor")
    if len(set(names)) != len(names):
        add("anchor_duplicate", "each anchor name once")
    kinds = {a.kind for a in out.anchors}
    for need in ("viewpoint", "surface"):
        if need not in kinds:
            add("anchor_missing", f"an environment needs at least one {need} anchor (cameras start at a viewpoint; "
                                  f"props sit on surfaces)")
    for name in brief.anchors:
        if name not in names:
            add("brief_anchor", f"the brief needs an anchor '{name}' ({brief.anchors[name]})")
    if len(out.shows) < 3:
        add("shows", "list at least 3 things the place visibly contains (\"shows\"): matching uses them")
    return issues


# ---- the prompt -----------------------------------------------------------------------------------------------------

def _source(ref: str) -> tuple[str, str]:
    c = kit.catalogue()[ref]
    kind, rest = c.id.split(":")[1].split("/")
    folder = ROOT / "library" / "kit" / kind / rest / str(c.version)
    return kit.dump(c), (folder / "index.tsx").read_text()


def prompt(brief, kind: str, style: str) -> tuple[str, str]:
    examples = [_source(ref) for ref in EXAMPLES[kind]]
    meta = "\n".join(m for m, _ in examples)
    code = "\n\n// ---- the next example ----\n\n".join(c for _, c in examples)
    contract = (ROOT / "player" / "src" / "runtime" / "kit-api.ts").read_text()
    system = P.render("system", contract=contract, roles=ROLES, max_chars=MAX_CODE, example_meta=meta,
                      example_code=code)
    base = ""
    if brief.base and brief.base in kit.catalogue():
        base_meta, base_code = _source(brief.base)
        base = P.render("base", base_ref=brief.base, base_meta=base_meta, base_code=base_code)
    shown = brief.model_dump(exclude={"used_in", "base", "style"}, exclude_defaults=True)
    user = P.render("user", brief=json.dumps(shown, ensure_ascii=False, indent=1), style=style, base=base)
    return system, user


QUICK_WAIT = 10.0           # first pass: a model without rate-limit room right now is skipped, not waited for


async def _call(models: list[str], system: str, messages: list[dict], schema, max_tokens: int, temperature: float):
    """The first model that answers, AVAILABILITY first: a pass over every model that skips any without room right
    now (rate limit) or that is overloaded, then, if none answered, a patient pass. Raises the last LLMError."""
    last: Exception | None = None
    for wait in (QUICK_WAIT, WAIT):
        for model in models:
            if model in _broken:              # refused this kind of request before (e.g. no vision, a schema)
                continue
            try:
                cap = max(max_tokens, GEMINI_MAX_TOKENS) if model.startswith("gemini") and max_tokens == MAX_TOKENS else max_tokens
                return model, await llm.complete_json(model, system, messages, schema, temperature=temperature,
                                                      max_wait=wait, max_tokens=cap)
            except llm.LLMBusy as e:          # no room now / overloaded: the next one
                last = e
            except llm.LLMError as e:         # refused or broken for this request: don't try it again
                _broken.add(model)
                last = e
            harness.record("builder", "model_fallback", rule="author_unavailable", model=model)
            log.info("%s unavailable for the Author (%s); trying the next", model, last)
    raise last or llm.LLMError("no Author model configured")


_broken: set[str] = set()


async def judge(brief, style: str, kind: str, before: Path, after: Path) -> tuple[JudgeVerdict | None, str | None, int]:
    what = {"prop": "Image 1: the component standing on the plinth. Image 2: after its animation played (if any).",
            "fx": "Image 1: the studio before the effect. Image 2: during the effect.",
            "env": "Image 1: the place, from where the camera starts. Image 2: the camera moved to one of its spots, "
                   "with a small test object (a snack packet) placed there."}[kind]
    messages = [{"role": "user", "content": P.render("judge_user", brief=brief.what, what_images=what),
                 "images": [before.read_bytes(), after.read_bytes()]}]
    try:
        model, r = await _call(models.for_role("judge"), P.render("judge_system", style=style), messages, JudgeVerdict,
                               1200, 0.2)
        return JudgeVerdict.model_validate_json(r.raw), model, r.tokens or 0
    except (llm.LLMError, ValidationError) as e:
        log.warning("no judge for %s: %s", brief.id, e)
        harness.record("builder", "author_unjudged", rule=type(e).__name__)
        return None, None, 0


# ---- one attempt ----------------------------------------------------------------------------------------------------

async def attempt(ctx: StepContext, name: str, brief, n: int, messages: list[dict], system: str,
                  assets: "sourcer.Assets | None" = None) -> dict:
    """One attempt, recorded. Returns {passed, out, issues, verdict, folder}."""
    kind, style = brief.kind, brief.style or "low_poly"
    t0, tokens, model = time.monotonic(), 0, None
    out: AuthorOut | None = None
    issues: list[Issue] = []
    verdict, judge_model, shots = None, None, []
    version = f"draft{n}"
    work = Path(tempfile.mkdtemp(prefix=f"yaadein-author-{name}-"))
    try:
        model, r = await _call(models.for_role("author"), system, messages, AuthorOut, MAX_TOKENS, 0.5)
        tokens += r.tokens or 0
        messages.append({"role": "assistant", "content": r.raw})
        try:
            out = AuthorOut.model_validate_json(r.raw)
        except ValidationError as e:
            if "EOF while parsing" in str(e):   # the reply was cut off: say why, so the next one is shorter
                issues = [Issue(path=name, rule="cut_off", message=(
                    f"your reply was cut off after {len(r.raw)} characters, so nothing could be built: write a much "
                    f"shorter component (under {MAX_CODE} characters of code: fewer meshes, use loops/maps instead "
                    f"of repeating JSX, no long comments)"))]
            else:
                issues = [Issue(path=name, rule="schema", message=f"{'.'.join(map(str, x['loc']))}: {x['msg']}")
                          for x in e.errors()[:5]]
        if out is not None and out.question.strip() and not out.code.strip():
            issues = [Issue(path=name, rule="question", message=out.question.strip()[:400])]
            out = None                       # nothing to build yet: build_one asks the Director
        elif out is not None:
            issues = code_issues(out, brief, kind)
        if out is not None and not issues:
            meta = component(name, kind, version, out)
            folder = work / "kit" / kind / name / version
            folder.mkdir(parents=True)
            (folder / "component.json").write_text(kit.dump(meta))
            (folder / "index.tsx").write_text(out.code)
            if assets is not None:
                assets.copy_into(folder)               # the sourced models and their credits
            script, manifest = CT.test_gift(meta.ref, kind, name, defaults(out), meta.animations,
                                            list(meta.footprint) if meta.footprint else None, style, meta.anchors)
            token = kit.use_gift_components(work / "kit")
            try:
                problems = validate(Script.model_validate(script), Manifest.model_validate(manifest), kit.catalogue())
            finally:
                kit.reset_gift_components(token)
            issues = [Issue(path=name, rule=p.rule, message=p.message) for p in problems]
            if not issues:
                try:
                    dist = await asyncio.to_thread(player_build.build, work / "dist", work / "kit", True)
                except player_build.SandboxError as e:
                    issues = [Issue(path=name, rule="compile", message=_compile_errors(str(e)))]
                else:
                    gift = CT.write_gift(work / "gift", script, manifest)
                    surfaces = [n for n, a in meta.anchors.items() if a.kind == "surface"][:CT.MAX_SURFACES]
                    rep = await CT.render(gift, dist, work / "shots", kind, name, bool(meta.animations), surfaces)
                    issues = rep.findings
                    shots = [p for p in (rep.before, rep.after) if p and p.exists()]
                    if not issues and len(shots) == 2:
                        verdict, judge_model, jt = await judge(brief, style, kind, *shots)
                        tokens += jt
                        if verdict is not None and not (verdict.looks_like_brief and verdict.score >= 3):
                            issues = [Issue(path=name, rule="judge", message=f"a reviewer looking at the render "
                                            f"(score {verdict.score}/5): " + "; ".join(verdict.problems[:5]))]
        passed = out is not None and not issues
        keys = _store_shots(ctx.build_id, name, n, shots)
        await _record(ctx.build_id, name, kind, n, brief, model, out, issues, keys, verdict, judge_model, passed,
                      tokens, time.monotonic() - t0, assets)
        await ctx.spend(Made(output=None, model=model, tokens=tokens, seconds=time.monotonic() - t0))
        harness.record("builder", "author_attempt", rule=issues[0].rule if issues else "passed", model=model,
                       attempt=n, component_kind=kind, judged=verdict is not None)
        if passed:                      # a candidate in the build's own components (build_one keeps the best)
            dest = player_build.components_dir(ctx.build_id) / kind / name / version
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(work / "kit" / kind / name / version, dest)
        return {"passed": passed, "out": out, "issues": issues, "verdict": verdict, "ref": f"gift:{kind}/{name}@{version}"}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _compile_errors(text: str) -> str:
    lines = [ln for ln in text.splitlines() if "error" in ln.lower() or "components/gift/" in ln]
    return ("it doesn't compile: " + " | ".join(lines[:6]) if lines else "it doesn't compile: " + text[-600:])[:1200]


def _store_shots(build_id: int, name: str, n: int, shots: list[Path]) -> list[str]:
    tag = f"author/{build_id}-{name}-{n}-{uuid.uuid4().hex[:8]}"
    keys = []
    for p in shots:
        storage.put(f"{tag}/{p.name}", p.read_bytes())
        keys.append(f"{tag}/{p.name}")
    return keys


async def _record(build_id, name, kind, n, brief, model, out, issues, keys, verdict, judge_model, passed, tokens, seconds,
                  assets=None):
    meta = out.model_dump(exclude={"code"}) if out else None
    if meta is not None and assets is not None and assets.key:
        meta["assets"] = {"key": assets.key, "models": assets.models}   # the curator copies them into the kit
    await db.execute(
        "INSERT INTO author_attempts (build_id, component, kind, attempt, brief, base_ref, model, meta, code, checks, "
        "screenshots, judge, passed, reason, tokens, seconds) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16)",
        build_id or None, name, kind, n, brief.model_dump(mode="json"), brief.base, model or "", meta, out.code if out else None,
        [{"rule": i.rule, "message": i.message} for i in issues], keys,
        {"model": judge_model, **verdict.model_dump()} if verdict else None, passed,
        f"{issues[0].rule}: {issues[0].message}"[:500] if issues else None, tokens, seconds)


# ---- one component, then the step ------------------------------------------------------------------------------------

class Answer(BaseModel):
    answer: str


async def clarify(ctx: StepContext, name: str, question: str) -> str | None:
    """An Author's question, answered by the Director from the design of the scenes that use this component. The
    answer is checked (short; none of the gift's people named: the Author never sees personal content) and the
    exchange is recorded in the build state's messages. None if no answer passes."""
    from yaadein.builder import director
    uses = [s.design for s in ctx.state.scenes for m in s.matches if m.get("build") == name]
    context = json.dumps([{"setting": u["setting"]["what"], "objects": [o["what"] for o in u["objects"]],
                           "interaction": u["interaction"]} for u in uses][:3], ensure_ascii=False)
    gift = await db.fetchrow("SELECT sender_name, recipient_name, nickname FROM gifts WHERE id = $1", ctx.state.gift_id)
    names = [v for v in (gift.values() if gift else []) if v]

    def check(a: Answer) -> list[Issue]:
        out = []
        if not a.answer.strip() or len(a.answer) > 400:
            out.append(Issue(path="answer", rule="answer_length", message="answer in one to three short sentences"))
        leaked = [n for n in names if re.search(rf"(?<!\w){re.escape(n.lower())}(?!\w)", a.answer.lower())]
        if leaked:
            out.append(Issue(path="answer", rule="personal_content", message=(
                "don't name the people: the component is generic and reusable; describe the thing only")))
        return out
    try:
        a = await director.ask(ctx, "clarify", name, director.P.render("clarify_system"),
                               director.P.render("clarify_user", brief=ctx.state.components[name].brief.what,
                                                 question=question, uses=context),
                               Answer, check, 600, temperature=0.3)
    except Exception as e:   # noqa: BLE001 (no answer: the Author builds from the brief as it is)
        log.info("no answer for %s: %s", name, e)
        harness.record("builder", "clarify_unanswered", rule=type(e).__name__)
        return None
    text = a.answer.strip()

    def note(state) -> None:
        state.messages.append(AgentMessage(kind="clarify", sender=f"author:{name}", to="director", about=name,
                                           text=question, answer=text))
    await ctx.apply(note)
    harness.record("builder", "clarified")
    return text


def _score(result: dict) -> int:
    v = result.get("verdict")
    return v.score if v is not None else 3       # unjudged: passed the code checks only


GOOD_ENOUGH = 4               # a pass the judge scores this high stops the attempts (improving 4 -> 4 is waste)


def _clean(result: dict) -> bool:
    v = result.get("verdict")
    return v is None or v.score >= GOOD_ENOUGH or not v.problems


async def build_one(ctx: StepContext, name: str) -> None:
    """Up to MAX_ATTEMPTS attempts, best of them: a failure goes back with exactly what went wrong; a pass with the
    reviewer's notes goes back to improve them; a clean pass stops early. The best-scoring pass wins."""
    c: ComponentState = ctx.state.components[name]
    brief = c.brief
    system, user = prompt(brief, brief.kind, brief.style or "low_poly")
    assets = await sourcer.source(brief, f"{ctx.build_id}-{name}")
    if assets.models:
        user += "\n\n" + P.render("models", models=sourcer.describe(assets))
    messages = [{"role": "user", "content": user}]
    passes: list[dict] = []
    last: dict = {}
    tried = 0
    asked = False                          # one question per component
    for n in range(c.attempts + 1, c.attempts + 1 + MAX_ATTEMPTS):
        try:
            last = await attempt(ctx, name, brief, n, messages, system, assets)
        except llm.LLMError as e:          # no Author model answered at all: leave it for us
            log.warning("Author for %s: no model available (%s)", name, e)
            last = {"passed": False, "issues": [Issue(path=name, rule="unavailable", message=str(e)[:300])]}
            break
        tried += 1
        question = next((i.message for i in last.get("issues", []) if i.rule == "question"), None)
        if question is not None:
            answer = await clarify(ctx, name, question) if not asked else None
            asked = True
            messages.append({"role": "user", "content": P.render("answer", answer=answer) if answer
                             else P.render("no_answer")})
            continue
        if last["passed"]:
            passes.append(last)
            if _clean(last):
                break
            v = last["verdict"]
            messages.append({"role": "user", "content": P.render("improve", score=v.score, problems="\n".join(
                f"- {p}" for p in v.problems[:6]))})
        else:
            code = "(the code above)" if last.get("out") is not None else "(no valid reply)"
            messages.append({"role": "user", "content": P.render("feedback", code=code, problems="\n".join(
                f"- {i.message}" for i in last["issues"]))})
    best = max(passes, key=lambda r: (_score(r), -passes.index(r)), default=None)
    folder = player_build.components_dir(ctx.build_id) / brief.kind / name
    if folder.is_dir():                    # keep only the winning version
        for v in folder.iterdir():
            if best is None or v.name != best["ref"].rsplit("@", 1)[1]:
                shutil.rmtree(v, ignore_errors=True)
    if best is not None:
        harness.record("builder", "author_built", rule=f"score_{_score(best)}", attempts=tried)

    def done(state) -> None:
        comp = state.components[name]
        comp.attempts += tried
        if best is not None:
            comp.status, comp.ref = "done", best["ref"]
            v = best.get("verdict")
            comp.findings = [Issue(path=name, rule="judge_note", message=p) for p in (v.problems[:3] if v else [])]
        else:
            comp.status = "by_hand"
            comp.findings = last.get("issues", [])[:5]
    await ctx.apply(done)


async def build_components(ctx: StepContext) -> None:
    """Step 2b: Authors build what the kit lacks (props and effects, in parallel), then anything still missing waits
    for us to build it by hand (match.build_components: the M3a pause)."""
    from yaadein.builder import match
    todo = [n for n, c in ctx.state.components.items() if c.status == "waiting" and c.brief.kind in KINDS]
    if todo:
        errors = await run_parallel(todo, lambda n: build_one(ctx, n))
        for e in errors:
            raise e
    simplify(ctx)
    kit.use_gift_components(player_build.components_dir(ctx.build_id))
    await match.build_components(ctx)


def simplify(ctx: StepContext) -> list[str]:
    """The fallback before waiting for us (proposal §2, "simplify"): a component nobody could build is left out of
    the gift where it isn't essential: a decorative object or effect is dropped from its scenes (a line placed on it
    moves to a screen caption). The setting and the object the recipient touches are essential: those still wait
    for us to build by hand. Returns the components dropped."""
    dropped = []
    for name, c in ctx.state.components.items():
        if c.status != "by_hand":
            continue
        uses = [(s, m) for s in ctx.state.scenes for m in s.matches if m.get("build") == name]
        essential = any(m["element"] in (s.design["setting"]["id"], s.design["interaction"]["target"]) for s, m in uses)
        if not uses or essential:
            continue
        for s, m in uses:
            el = m["element"]
            m["verdict"] = "dropped"
            s.design["objects"] = [o for o in s.design["objects"] if o["id"] != el]
            s.design["effects"] = [e for e in s.design["effects"] if e["id"] != el]
            for line in s.design["lines"]:
                if line["where"] == el:
                    line["where"] = "screen_bottom"
        c.status = "failed"
        c.findings = [*c.findings[:4], Issue(path=name, rule="dropped", message="left out of the gift: not essential, "
                                                                                 "and it couldn't be built")]
        harness.record("builder", "simplified", rule="dropped_component", uses=len(uses))
        dropped.append(name)
    return dropped
