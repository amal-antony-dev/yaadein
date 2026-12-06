// Entry point. Two ways in:
//  - a published gift (/g/<code>/): the server injects window.__YAADEIN_GIFT__ (public info only); the Gate shows the
//    lock, and the scene and its texts download only after the server accepts the answer (DESIGN.md §5);
//  - local development and tests: /gift/scene.json and /gift/manifest.json from library/gifts/<GIFT>/, no lock.
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Fallback2D } from "./runtime/Fallback2D";
import { Gate, type Content, type GiftConfig } from "./runtime/Gate";
import { Loading } from "./runtime/Loading";
import { localMedia } from "./runtime/photos";
import { Player } from "./runtime/Player";
import { detectQuality, webglAvailable } from "./runtime/quality";
import type { Manifest, Script } from "./runtime/types";
import "./runtime/fonts/fonts.css";
import "./styles.css";

(window as any).__yaadein = { events: [] as string[], scene: null as string | null, ready: false, locked: false,
                             photos: { loaded: [] as string[], failed: [] as string[] } };
const params = new URLSearchParams(location.search);

function Gift({ script, manifest, media }: { script: Script; manifest: Manifest; media?: Record<string, string> }) {
  (window as any).__yaadein.ready = true;
  return webglAvailable() && !params.has("2d")
    ? <Player script={script} manifest={manifest} quality={detectQuality()} debug={params.has("debug")} media={media} />
    : <Fallback2D script={script} manifest={manifest} media={media} />;
}

/** A published gift: its photos are fetched once the lock opens (their signed links expire in minutes). */
function Published({ c }: { c: Content }) {
  const [media, setMedia] = useState<Record<string, string> | null>(null);
  useEffect(() => { localMedia(c.media ?? {}).then(setMedia, () => setMedia({})); }, [c]);
  const [background, accent] = c.scene.theme.palette;
  return media ? <Gift script={c.scene} manifest={c.manifest} media={media} /> : <Loading color={accent} background={background} />;
}

const failed = <div className="error">This gift couldn't be opened right now. Please try again in a moment.</div>;

async function main() {
  const root = createRoot(document.getElementById("root")!);
  const published = (window as any).__YAADEIN_GIFT__ as GiftConfig | undefined;
  if (published) {
    root.render(<Gate cfg={published}>{(c) => <Published c={c} />}</Gate>);
    return;
  }
  try {
    const [script, manifest] = await Promise.all([
      fetch("gift/scene.json").then((r) => (r.ok ? r.json() : Promise.reject(new Error("scene.json missing")))) as Promise<Script>,
      fetch("gift/manifest.json").then((r) => (r.ok ? r.json() : Promise.reject(new Error("manifest.json missing")))) as Promise<Manifest>,
    ]);
    const style = params.get("style");   // local preview only: try another style
    if (style) script.theme = { ...script.theme, style };
    root.render(<Gift script={script} manifest={manifest} />);
  } catch (e) {
    root.render(failed);
    console.error(e);
  }
}
main();
