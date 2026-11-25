// For devices without WebGL: the same story as a simple sequence of cards (texts only), so a gift never fails to open.
import { useState } from "react";
import { FONTS, look as lookOf } from "./theme";
import type { Manifest, Script } from "./types";

export function Fallback2D({ script, manifest }: { script: Script; manifest: Manifest }) {
  const look = lookOf(script.theme);
  const cards = script.scenes.map((s) => ({
    title: s.title,
    lines: s.timeline.filter((c) => c.do === "show" && c.text).map((c) => manifest.editables[c.text!]?.value).filter(Boolean),
  }));
  if (script.ending) cards.push({ title: "", lines: [manifest.editables[script.ending.text]?.value,
                                                     script.ending.then ? manifest.editables[script.ending.then]?.value : ""].filter(Boolean) });
  const [i, setI] = useState(0);
  const card = cards[i];
  return (
    <div className="fallback" style={{ background: look.background, color: look.text, fontFamily: FONTS[script.theme.font] }}
         data-testid="fallback">
      {card.title && <h2>{card.title}</h2>}
      {card.lines.map((l, k) => <p key={k}>{l}</p>)}
      {i < cards.length - 1 && <button className="continue" onClick={() => setI(i + 1)}>Continue</button>}
    </div>
  );
}
