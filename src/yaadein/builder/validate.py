"""Static validation of a script + manifest against the kit, before anything renders (DESIGN.md §4.3, §4.4).

Returns a list of Issues (empty = valid). Each issue names its rule, so failures can be counted (harness signals)
and fed back to the Director as precise corrections.
"""

import re
from dataclasses import dataclass

import jsonschema

from yaadein.core import styles

from yaadein.core.schemas.scene import SCREEN_ANCHORS, KitComponent, Manifest, Script, photo_params

EXPECTED_KIND = {"environment": "env", "prop": "prop", "effect": "fx", "camera": "cam", "style": "text",
                 "transition": "transition", "music": "music", "sound": "music"}


@dataclass
class Issue:
    path: str
    rule: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message} [{self.rule}]"


def validate(script: Script, manifest: Manifest, kit: dict[str, KitComponent]) -> list[Issue]:
    issues: list[Issue] = []
    add = lambda path, rule, msg: issues.append(Issue(path, rule, msg))  # noqa: E731

    def component(ref: str | None, role: str, path: str, params: dict | None = None) -> KitComponent | None:
        if ref is None:
            return None
        c = kit.get(ref)
        if c is None:
            add(path, "unknown_component", f"component {ref} doesn't exist")
            return None
        if c.kind != EXPECTED_KIND[role]:
            add(path, "wrong_kind", f"{ref} is a {c.kind}, but a {EXPECTED_KIND[role]} is needed here")
        if c.status == "deprecated":
            add(path, "deprecated_component", f"{ref} is deprecated")
        if not styles.supports(c.styles, script.theme.style):
            add(path, "style_mismatch", f"{ref} supports styles {c.styles}, not '{script.theme.style}'")
        if params is not None:
            for err in jsonschema.Draft202012Validator(c.params).iter_errors(params):
                where = ".".join(str(p) for p in err.absolute_path) or "params"
                add(f"{path}.params", "bad_param", f"{where}: {err.message}")
        return c

    def editable(eid: str | None, path: str) -> None:
        if eid is not None and eid not in manifest.editables:
            add(path, "unknown_text", f"text '{eid}' isn't in the manifest")

    if script.theme.music:
        component(script.theme.music.use, "music", "theme.music", script.theme.music.params)

    if sum(s.signature for s in script.scenes) != 1:
        add("scenes", "signature_count", "exactly one scene must be the signature moment")
    ids = [s.id for s in script.scenes]
    for dup in {i for i in ids if ids.count(i) > 1}:
        add("scenes", "duplicate_scene", f"scene id '{dup}' is used twice")

    used_texts: set[str] = set()
    used_photos: set[str] = set()

    def photos(c: KitComponent | None, params: dict, path: str) -> None:
        """Photo parameters must name one of the gift's photos; a shown photo shows its caption too."""
        for name in photo_params(c) if c else []:
            pid = params.get(name)
            if pid is None:
                continue
            if pid not in manifest.photos:
                add(f"{path}.params", "unknown_photo", f"{name}: '{pid}' isn't one of the gift's photos "
                                                       f"({sorted(manifest.photos) or 'none'})")
                continue
            used_photos.add(pid)
            if manifest.photos[pid].caption:
                used_texts.add(manifest.photos[pid].caption)

    for si, scene in enumerate(script.scenes):
        sp = f"scenes[{si}:{scene.id}]"
        env = component(scene.environment.use, "environment", f"{sp}.environment", scene.environment.params)
        anchors = env.anchors if env else {}

        # props on anchors
        props: dict[str, KitComponent | None] = {}
        load: dict[str, int] = {}
        for pi, prop in enumerate(scene.props):
            pp = f"{sp}.props[{pi}:{prop.id}]"
            if prop.id in props:
                add(pp, "duplicate_prop", f"prop id '{prop.id}' is used twice in this scene")
            c = component(prop.use, "prop", pp, prop.params)
            photos(c, prop.params, pp)
            props[prop.id] = c
            a = anchors.get(prop.at)
            if env and a is None:
                add(pp, "unknown_anchor", f"'{prop.at}' isn't an anchor of {env.ref} (has: {sorted(anchors)})")
            elif a is not None:
                if a.kind != "surface":
                    add(pp, "anchor_kind", f"props go on surfaces; '{prop.at}' is a {a.kind}")
                load[prop.at] = load.get(prop.at, 0) + 1
                if load[prop.at] > a.holds:
                    add(pp, "anchor_full", f"'{prop.at}' holds {a.holds} prop(s)")
                if c and c.footprint and a.size and (c.footprint[0] > a.size[0] or c.footprint[1] > a.size[1]):
                    add(pp, "too_big", f"{c.ref} ({c.footprint} m) doesn't fit on '{prop.at}' ({a.size} m)")

        # props sharing a surface without offsets stand side by side across its width (the player spreads them)
        sharing: dict[str, list] = {}
        for prop in scene.props:
            if prop.offset is None and prop.at in anchors:
                sharing.setdefault(prop.at, []).append(props.get(prop.id))
        for at, comps in sharing.items():
            a = anchors[at]
            widths = [c.footprint[0] for c in comps if c and c.footprint]
            if len(comps) > 1 and a.size and sum(widths) > a.size[0]:
                add(f"{sp}.props", "anchor_crowded", f"{len(comps)} props side by side on '{at}' need "
                                                     f"{sum(widths):.2f} m, but it is {a.size[0]} m wide: use another spot")

        effects = {}
        for ei, eff in enumerate(scene.effects):
            ep = f"{sp}.effects[{ei}]"
            component(eff.use, "effect", ep, eff.params)
            if eff.id:
                effects[eff.id] = eff
            if eff.at and env and eff.at not in anchors:
                add(ep, "unknown_anchor", f"'{eff.at}' isn't an anchor of {env.ref}")

        # timeline: what can fire, and can the scene be finished?
        has_camera = any(c.do == "camera" for c in scene.timeline)
        has_effect = any(c.do == "effect" for c in scene.timeline)
        continues = False
        for ci, cue in enumerate(scene.timeline):
            cp = f"{sp}.timeline[{ci}]"
            if cue.at.startswith(("tap:", "hold:")):
                target = cue.at.split(":", 1)[1]
                if target not in props:
                    add(cp, "unknown_target", f"'{cue.at}' refers to '{target}', which isn't a prop in this scene")
            if cue.at == "camera_done" and not has_camera:
                add(cp, "never_fires", "camera_done, but this scene has no camera move")
            if cue.at == "effect_done" and not has_effect:
                add(cp, "never_fires", "effect_done, but this scene has no effect cue")
            _check_cue(cue, cp, scene, props, effects, anchors, env, add, component, editable, used_texts)
            continues = continues or cue.do == "allow_continue"
        if not continues:
            add(sp, "no_continue", "the scene never allows continuing, so the recipient would be stuck")
        plays: dict[tuple[str, str], int] = {}    # a prop plays one animation at a time: a second at the same moment
        for cue in scene.timeline:                 # replaces the first, which then never shows
            if cue.do == "play" and cue.target:
                plays[(cue.at, cue.target)] = plays.get((cue.at, cue.target), 0) + 1
        for (at, target), n in plays.items():
            if n > 1:
                add(sp, "two_animations_at_once", f"'{target}' is asked to play {n} animations at '{at}', but a prop "
                                                  f"plays one at a time: keep one, or start the other later")
        for pi, prop in enumerate(scene.props):   # a covered photo must be uncovered, or it is never seen
            c = props.get(prop.id)
            spec = c.params.get("properties", {}).get("hidden_until_reveal", {}) if c else {}
            uncover = spec.get("revealed_by", ["reveal"])
            if prop.params.get("hidden_until_reveal") and not any(
                    q.do == "play" and q.target == prop.id and q.animation in uncover for q in scene.timeline):
                add(f"{sp}.props[{pi}:{prop.id}]", "never_revealed", f"'{prop.id}' stays hidden until it plays "
                                                                       f"{' or '.join(uncover)}: add that play cue, "
                                                                       f"or don't hide it")
        if scene.next:
            component(scene.next.use, "transition", f"{sp}.next", scene.next.params)

    if script.ending:
        component(script.ending.style, "style", "ending.style")
        editable(script.ending.text, "ending.text")
        editable(script.ending.then, "ending.then")
        used_texts |= {script.ending.text, *([script.ending.then] if script.ending.then else [])}

    for eid, e in manifest.editables.items():
        if len(e.value) > e.max_chars:
            add(f"manifest.{eid}", "text_too_long", f"{len(e.value)} characters, limit {e.max_chars}")
        if e.max_lines and e.value.count("\n") + 1 > e.max_lines:
            add(f"manifest.{eid}", "too_many_lines", f"more than {e.max_lines} lines")
        if not re.match(r"^(answer:\d+|concept|drafted|caption)$", e.source):
            add(f"manifest.{eid}", "bad_source", "source must be answer:<n>, concept, drafted or caption")
        if eid not in used_texts:
            add(f"manifest.{eid}", "unused_text", "this text isn't shown anywhere in the script")
    for pid, photo in manifest.photos.items():
        if pid not in used_photos:     # personal media ships only if the gift shows it
            add(f"manifest.photos.{pid}", "unused_photo", "this photo isn't shown anywhere in the script")
        if photo.caption and photo.caption not in manifest.editables:
            add(f"manifest.photos.{pid}", "unknown_text", f"caption text '{photo.caption}' isn't in the manifest")
    return issues


def _check_cue(cue, cp, scene, props, effects, anchors, env, add, component, editable, used_texts) -> None:
    def need(*fields):
        missing = [f for f in fields if getattr(cue, f) is None]
        if missing:
            add(cp, "missing_field", f"'{cue.do}' needs {', '.join(f.rstrip('_') for f in missing)}")
        return not missing

    def anchor(name, kinds, field):
        if name is None or env is None:
            return
        a = anchors.get(name)
        if a is None:
            add(cp, "unknown_anchor", f"{field} '{name}' isn't an anchor of {env.ref}")
        elif a.kind not in kinds:
            add(cp, "anchor_kind", f"{field} '{name}' is a {a.kind}; needs {' or '.join(kinds)}")

    if cue.do == "camera":
        if need("use", "seconds"):
            component(cue.use, "camera", cp, cue.params)
        if cue.from_ is None and cue.around is None:
            add(cp, "missing_field", "a camera move needs 'from' (and 'to') or 'around'")
        anchor(cue.from_, ("viewpoint",), "from")
        anchor(cue.to, ("viewpoint", "point", "surface"), "to")
        anchor(cue.around, ("point", "surface"), "around")
    elif cue.do == "show":
        if need("text", "style", "on"):
            editable(cue.text, cp)
            used_texts.add(cue.text)
            component(cue.style, "style", cp)
            if cue.on not in SCREEN_ANCHORS:
                anchor(cue.on, ("surface", "point"), "on")
    elif cue.do in ("hint", "play"):
        if need("target") and cue.target not in props:
            add(cp, "unknown_target", f"'{cue.target}' isn't a prop in this scene")
        if cue.do == "play" and need("animation"):
            c = props.get(cue.target)
            if c and cue.animation not in c.animations:
                add(cp, "unknown_animation", f"{c.ref} has no animation '{cue.animation}' (has {c.animations})")
    elif cue.do == "effect":
        if need("use"):
            component(cue.use, "effect", cp, cue.params)
        if cue.target and cue.target not in props and cue.target not in effects:
            anchor(cue.target, ("point", "surface", "viewpoint"), "target")
    elif cue.do == "sound":
        if need("use"):
            component(cue.use, "sound", cp, cue.params)
