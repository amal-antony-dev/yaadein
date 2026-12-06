// The credits for what a gift uses: every recorded asset (fonts, 3D models, music) of its components, from their
// assets.json files. Poly Pizza models are named as provided by Poly Pizza, with a link (their API terms).
import { useState } from "react";
import { credits as allCredits } from "../kit/registry.generated";
import { FONT_CREDITS } from "./theme";
import type { Credit, Script } from "./types";

export function usedRefs(script: Script): string[] {
  const refs = new Set<string>();
  if (script.theme.music) refs.add(script.theme.music.use);
  if (script.ending) refs.add(script.ending.style);
  for (const s of script.scenes) {
    refs.add(s.environment.use);
    s.props?.forEach((p) => refs.add(p.use));
    s.effects?.forEach((e) => refs.add(e.use));
    if (s.next) refs.add(s.next.use);
    s.timeline.forEach((c) => { if (c.use) refs.add(c.use); if (c.style) refs.add(c.style); });
  }
  return [...refs];
}

export function creditsFor(script: Script): Credit[] {
  const seen = new Set<string>();
  const font = FONT_CREDITS[script.theme.font];
  return [...usedRefs(script).flatMap((r) => allCredits[r] ?? []), ...(font ? [font] : [])]
    .filter((c) => !seen.has(c.source) && !!seen.add(c.source));
}

export function Credits({ script }: { script: Script }) {
  const [open, setOpen] = useState(false);
  const list = creditsFor(script);
  if (!list.length) return null;
  const viaPolyPizza = list.some((c) => c.via?.startsWith("Poly Pizza"));
  return (
    <div className="credits" data-testid="credits">
      <button className="credits-toggle" onClick={() => setOpen(!open)}>{open ? "Close credits" : "Credits"}</button>
      {open && (
        <ul>
          {list.map((c) => (
            <li key={c.source}>
              <a href={c.source} target="_blank" rel="noreferrer">{c.what}</a> by {c.author} ({c.licence})
            </li>
          ))}
          {viaPolyPizza && <li>3D models provided by <a href="https://poly.pizza" target="_blank" rel="noreferrer">Poly Pizza</a></li>}
        </ul>
      )}
    </div>
  );
}
