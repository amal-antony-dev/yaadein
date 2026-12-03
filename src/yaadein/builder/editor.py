"""The Editor: turns what a check found into ONE clear repair summary for the model that has to fix it.

Code, not a model: merging structured findings needs no judgement, and a model call would only cost. It
- merges the same problem seen on the phone and the laptop into one line ("on the phone and the laptop");
- groups the problems by objective, most serious first: what breaks the gift, then framing, then texts;
- adds a lesson where we have one for that rule (prompts/lessons.yaml: written by us from real failures; from
  loop 3 on, changed only through the change protocol, DESIGN.md §8).

Findings come with structured paths: "scene1:phone:murukku_packet" (scene, viewport, subject) from the
play-through; other checks may use plain paths.
"""

from collections import OrderedDict
from pathlib import Path

import yaml

from yaadein.builder.state import Issue
from yaadein.core import harness

LESSONS_FILE = Path(__file__).parent / "prompts" / "lessons.yaml"
OBJECTIVES = [   # (heading, rules), in the order to fix them
    ("What breaks the gift", {"console_error", "outside_request", "no_start", "stuck", "camera_never_settles",
                              "prop_missing", "no_hint", "dead_interaction", "text_missing", "text_wrong",
                              "no_ending"}),
    ("Framing", {"hint_off_screen", "out_of_frame", "hidden", "cramped", "too_small"}),
    ("Texts", {"text_off_screen", "text_too_many_lines"}),
]


def lessons() -> dict[str, str]:
    data = yaml.safe_load(LESSONS_FILE.read_text()) if LESSONS_FILE.exists() else None
    return {str(k): " ".join(str(v).split()) for k, v in (data or {}).items()}


def _parts(path: str) -> tuple[str, str | None, str | None]:
    bits = path.split(":")
    return bits[0], (bits[1] if len(bits) > 1 else None), (bits[2] if len(bits) > 2 else None)


def merge(findings: list[Issue]) -> list[tuple[Issue, list[str]]]:
    """One entry per (rule, subject): the first finding, and the viewports it was seen on."""
    merged: OrderedDict[tuple, tuple[Issue, list[str]]] = OrderedDict()
    for f in findings:
        scene, view, subject = _parts(f.path)
        key = (scene, f.rule, subject or f.message)
        if key not in merged:
            merged[key] = (f, [])
        if view and view not in merged[key][1]:
            merged[key][1].append(view)
    return list(merged.values())


def summary(findings: list[Issue]) -> str:
    """The repair summary: numbered, grouped by objective, merged across viewports, with lessons."""
    known = lessons()
    groups: list[tuple[str, list[tuple[Issue, list[str]]]]] = []
    seen_rules: set[str] = set()
    items = merge(findings)
    for heading, rules in OBJECTIVES:
        hits = [x for x in items if x[0].rule in rules]
        if hits:
            groups.append((heading, hits))
        seen_rules |= rules
    rest = [x for x in items if x[0].rule not in seen_rules]
    if rest:
        groups.append(("Other", rest))
    lines, n, taught = [], 0, set()
    for heading, hits in groups:
        lines.append(f"{heading}:")
        for f, views in hits:
            n += 1
            where = f" (on the {' and the '.join(views)})" if views else ""
            lines.append(f"{n}. {f.message}{where}")
            if f.rule in known and f.rule not in taught:
                lines.append(f"   Lesson: {known[f.rule]}")
                taught.add(f.rule)
                harness.record("builder", "lesson_used", rule=f.rule)      # the pruner weighs lessons by use
    return "\n".join(lines)
