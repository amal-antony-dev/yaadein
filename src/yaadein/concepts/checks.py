"""Code checks on one concept: references are real, ratings honest, structure sound."""

from yaadein.concepts.brief import Brief
from yaadein.concepts.catalogue import RANK, catalogue
from yaadein.concepts.schemas import Concept


def concept_issues(c: Concept, brief: Brief, target: str) -> list[str]:
    caps = catalogue()
    issues = []
    signatures = sum(s.signature for s in c.scenes)
    if signatures != 1:
        issues.append(f"has {signatures} signature moments; exactly 1 is required")
    if not 3 <= len(c.scenes) <= 6:
        issues.append(f"has {len(c.scenes)} scenes; 3-6 are required")
    for i, s in enumerate(c.scenes, 1):
        bad = [n for n in s.uses_answers if n not in brief.usable]
        if bad:
            issues.append(f"scene {i} cites answers {bad} that don't exist (valid: {sorted(brief.usable)})")
        if not s.uses_answers and not s.uses_photos:
            issues.append(f"scene {i} uses none of the sender's answers or photos")
        elif s.uses_answers and all(n in brief.tapped for n in s.uses_answers if n in brief.usable) \
                and not s.uses_photos:
            issues.append(f"scene {i} is built only on tapped (vague) answers")
        bad_photos = [p for p in s.uses_photos if p not in brief.photos]
        if bad_photos:
            issues.append(f"scene {i} uses photos {bad_photos} that don't exist")
        for p in s.parts:
            cap = caps.get(p.capability)
            if p.capability != "none" and cap is None:
                issues.append(f"scene {i}: unknown capability '{p.capability}'")
            elif cap and RANK[p.status] < RANK[cap.status(target)]:
                issues.append(f"scene {i}: '{p.element}' rated {p.status} but the catalogue says {cap.status(target)}")
            if p.status == "red" and not p.alternative.strip():
                issues.append(f"scene {i}: red part '{p.element}' has no alternative")
    return issues
