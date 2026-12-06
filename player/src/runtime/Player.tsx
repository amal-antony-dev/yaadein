// Plays the gift: scenes in order, tap to continue, transitions, then the ending letter. Owns each scene's store
// and event bus; the canvas content is in SceneView, screen text and controls are DOM overlays.
import { PerformanceMonitor } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { registry } from "../kit/registry.generated";
import { Credits } from "./Credits";
import { StyleContext } from "./materials";
import { Outlines, StyleOverlay } from "./StyleLayer";
import { styleOf } from "./styles";
import { PhotoContext } from "./photos";
import { maxDpr, type Quality } from "./quality";
import { EventBus, SceneStore, useSceneState } from "./sceneState";
import { SceneView } from "./SceneView";
import { FONTS, look as lookOf } from "./theme";
import { runTimeline } from "./timeline";
import type { Manifest, Script } from "./types";
import { kitName } from "./types";

type Phase = { kind: "scene"; index: number } | { kind: "transition"; index: number; style: string; color?: string } | { kind: "ending" };

export function Player({ script, manifest, quality, debug, media }: { script: Script; manifest: Manifest; quality: Quality; debug: boolean;
                                                                media?: Record<string, string> }) {
  // photo files: from the gift folder (local, tests, preview) or the published gift's fetched media
  const photos = useMemo(() => ({ manifest, url: (file: string) => media?.[file.replace(/^media\//, "")] ?? `gift/${file}` }),
                         [manifest, media]);
  const startAt = Math.max(0, script.scenes.findIndex((s) => s.id === new URLSearchParams(location.search).get("scene")));
  const [phase, setPhase] = useState<Phase>({ kind: "scene", index: startAt });
  const [dpr, setDpr] = useState(maxDpr[quality]);
  const look = useMemo(() => lookOf(script.theme), [script.theme]);
  const style = useMemo(() => styleOf(script.theme.style), [script.theme.style]);
  useEffect(() => {
    const hook = (window as any).__yaadein;
    if (hook) hook.style = { requested: script.theme.style, applied: style.id, outlines: 0, overlay: style.def.overlay ?? null };
  }, [script.theme.style, style]);
  const index = phase.kind === "ending" ? script.scenes.length - 1 : phase.index;
  const scene = script.scenes[index];
  const store = useMemo(() => new SceneStore(), [index]);
  const bus = useMemo(() => new EventBus(), [index]);
  const state = useSceneState(store);
  const [muted, setMuted] = useState(false);
  const Music = script.theme.music ? registry[script.theme.music.use]?.component : undefined;

  useEffect(() => {
    const hook = (window as any).__yaadein;
    if (hook) hook.scene = phase.kind === "ending" ? "ending" : scene.id;
  }, [phase, scene.id]);

  const onReady = useCallback(() => {
    const stop = runTimeline(scene, bus, store, () => {});
    return stop;
  }, [scene, bus, store]);
  useEffect(() => () => bus.clear(), [bus]);
  // the ending letter stands alone: clear the last scene's texts, hints and continue button
  useEffect(() => { if (phase.kind === "ending") store.reset(); }, [phase.kind, store]);

  const next = useCallback(() => {
    if (phase.kind !== "scene" || !state.canContinue) return;
    const t = scene.next;
    const after = () => setPhase(phase.index + 1 < script.scenes.length ? { kind: "scene", index: phase.index + 1 } : { kind: "ending" });
    if (!t) return after();
    setPhase({ kind: "transition", index: phase.index, style: kitName(t.use), color: t.params?.color as string | undefined });
    window.setTimeout(after, 900);
  }, [phase, state.canContinue, scene, script.scenes.length]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if ([" ", "Enter", "ArrowRight"].includes(e.key)) next(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [next]);

  const screenTexts = state.texts.filter((t) => t.on.startsWith("screen."));
  return (
    <div className={`player style-${style.id}`} style={{ background: look.background, fontFamily: FONTS[script.theme.font], color: look.text,
                                       ["--accent" as any]: look.accent }}>
      <Canvas dpr={[1, dpr]} camera={{ fov: 50, near: 0.1, far: 500, position: [0, 1.6, 4.5] }} gl={{ antialias: quality !== "low" }}>
        <color attach="background" args={[look.background]} />
        <fog attach="fog" args={[look.background, 8, 22]} />
        <ambientLight color={look.ambient.color} intensity={look.ambient.intensity * style.def.light.ambient} />
        <directionalLight color={look.sun.color} intensity={look.sun.intensity * style.def.light.sun} position={look.sun.position} />
        <Outlines def={style.def} look={look} />
        <PerformanceMonitor onDecline={() => setDpr((d) => Math.max(1, d - 0.25))} />
        <StyleContext.Provider value={{ style: style.id, look }}>
          <PhotoContext.Provider value={photos}>
            <SceneView key={scene.id} scene={scene} store={store} bus={bus} look={look} style={style.id}
                       quality={quality} manifest={manifest} debug={debug} onReady={onReady} />
          </PhotoContext.Provider>
        </StyleContext.Provider>
      </Canvas>
      <StyleOverlay def={style.def} />

      <div className="screen-texts">
        {(["top", "center", "bottom"] as const).map((pos) => (
          <div key={pos} className={`screen-${pos}`}>
            {screenTexts.filter((t) => t.on === `screen.${pos}`).map((t) => (
              <p key={t.id} className={`text text-${kitName(t.style)}`} data-testid={`text-${t.id}`}>{manifest.editables[t.id]?.value}</p>
            ))}
          </div>
        ))}
      </div>

      {phase.kind === "scene" && state.canContinue && (
        <button className="continue" data-testid="continue" onClick={next}>Continue</button>
      )}
      {phase.kind === "transition" && (
        <div className={`transition transition-${phase.style}`} style={{ ["--to" as any]: phase.color ?? look.background }} />
      )}
      {phase.kind === "ending" && script.ending && (
        <div className="ending" data-testid="ending">
          <div className={`letter text-${kitName(script.ending.style)}`}>
            <p className="letter-body">{manifest.editables[script.ending.text]?.value}</p>
            {script.ending.then && <p className="signoff">{manifest.editables[script.ending.then]?.value}</p>}
          </div>
          <Credits script={script} />
        </div>
      )}
      {Music && (
        <>
          <Suspense fallback={null}><Music volume={script.theme.music!.volume ?? 0.6} muted={muted} /></Suspense>
          <button className="mute" data-testid="mute" aria-label={muted ? "Sound on" : "Sound off"} onClick={() => setMuted(!muted)}>
            {muted ? "♪ off" : "♪ on"}
          </button>
        </>
      )}
      {debug && <div className="debug">scene: {phase.kind === "ending" ? "ending" : scene.id} · quality: {quality}</div>}
    </div>
  );
}
