// For devices without WebGL: the same story as a simple sequence of cards (its texts and photos), so a gift never
// fails to open.
import { useState } from "react";
import { FONTS, look as lookOf } from "./theme";
import type { Manifest, Script } from "./types";

export function Fallback2D({ script, manifest, media }: { script: Script; manifest: Manifest; media?: Record<string, string> }) {
  const look = lookOf(script.theme);
  const src = (file: string) => media?.[file.replace(/^media\//, "")] ?? `gift/${file}`;
  const photosOf = (s: Script["scenes"][number]) => (s.props ?? []).flatMap((p) => Object.entries(p.params ?? {})
    .filter(([k, v]) => (k === "photo" || k.startsWith("photo_")) && typeof v === "string" && manifest.photos?.[v as string])
    .map(([, v]) => manifest.photos![v as string]));
  const cards = script.scenes.map((s) => ({
    title: s.title,
    lines: s.timeline.filter((c) => c.do === "show" && c.text).map((c) => manifest.editables[c.text!]?.value).filter(Boolean),
    photos: photosOf(s),
  }));
  if (script.ending) cards.push({ title: "", photos: [], lines: [manifest.editables[script.ending.text]?.value,
                                                     script.ending.then ? manifest.editables[script.ending.then]?.value : ""].filter(Boolean) });
  const [i, setI] = useState(0);
  const card = cards[i];
  return (
    <div className="fallback" style={{ background: look.background, color: look.text, fontFamily: FONTS[script.theme.font] }}
         data-testid="fallback">
      {card.title && <h2>{card.title}</h2>}
      {card.photos.map((ph) => (
        <figure key={ph.file} className="fallback-photo">
          <img src={src(ph.file)} alt="" />
          {ph.caption && manifest.editables[ph.caption] && <figcaption>{manifest.editables[ph.caption].value}</figcaption>}
        </figure>
      ))}
      {card.lines.map((l, k) => <p key={k}>{l}</p>)}
      {i < cards.length - 1 && <button className="continue" onClick={() => setI(i + 1)}>Continue</button>}
    </div>
  );
}
