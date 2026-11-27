// Capability probe (M0.6): plays every scene of the dev gift at each quality level on THIS device and measures what
// the recipient would get: frames per second, slow frames, draw calls, triangles, bytes loaded, time to the first
// scene. A run restarts if the page is hidden (browsers throttle hidden pages). Results are shown, and saved by the preview server to var/probes/ (see vite.config.ts).
//   npm run probe   then open http://<this computer's address>:5177/probe.html on the phone
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { StyleContext } from "./runtime/materials";
import { detectQuality, maxDpr, webglAvailable, type Quality } from "./runtime/quality";
import { EventBus, SceneStore } from "./runtime/sceneState";
import { SceneView } from "./runtime/SceneView";
import { look as lookOf } from "./runtime/theme";
import { runTimeline } from "./runtime/timeline";
import type { Manifest, Script } from "./runtime/types";
import "./styles.css";

const WARMUP_S = 2, MEASURE_S = 6;
const params = new URLSearchParams(location.search);
const QUALITIES = (params.get("q")?.split(",") ?? ["low", "medium", "high"]) as Quality[];

interface Run { scene: string; quality: Quality; dpr: number; fps: number; fps_1pct_low: number; frame_ms_p95: number;
                calls: number; triangles: number; ready_ms: number }

function device() {
  const c = document.createElement("canvas"), gl = (c.getContext("webgl2") ?? c.getContext("webgl")) as WebGLRenderingContext | null;
  const dbg = gl?.getExtension("WEBGL_debug_renderer_info");
  return {
    user_agent: navigator.userAgent, screen: [screen.width, screen.height], dpr: devicePixelRatio,
    viewport: [innerWidth, innerHeight], cores: navigator.hardwareConcurrency ?? null, memory_gb: (navigator as any).deviceMemory ?? null,
    webgl2: !!c.getContext("webgl2"), gpu: dbg && gl ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : gl?.getParameter(gl.RENDERER) ?? null,
    max_texture: gl?.getParameter(gl.MAX_TEXTURE_SIZE) ?? null, detected_quality: detectQuality(),
  };
}

function bytesLoaded() {
  const entries = performance.getEntriesByType("resource") as PerformanceResourceTiming[];
  const nav = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
  const sum = (xs: PerformanceResourceTiming[], k: "transferSize" | "decodedBodySize") => xs.reduce((n, e) => n + (e[k] || 0), 0);
  return { transferred_kb: Math.round((sum(entries, "transferSize") + (nav?.transferSize ?? 0)) / 1024),
           decoded_kb: Math.round(sum(entries, "decodedBodySize") / 1024), files: entries.length };
}

/** Counts frames after the warm-up and reports once the window is over. */
function Meter({ onDone }: { onDone: (m: Omit<Run, "scene" | "quality" | "dpr" | "ready_ms">) => void }) {
  const gl = useThree((s) => s.gl);
  const t0 = useRef<number | null>(null), frames = useRef<number[]>([]), info = useRef({ calls: 0, triangles: 0 }), done = useRef(false);
  useFrame(({ clock }, dt) => {
    // a hidden or covered page is throttled by the browser (about 1 frame a second): start this measurement again
    if (document.hidden || dt > 0.5) { t0.current = null; frames.current = []; return; }
    if (t0.current === null) t0.current = clock.elapsedTime;
    const t = clock.elapsedTime - t0.current;
    if (t < WARMUP_S || done.current) return;
    frames.current.push(dt * 1000);
    info.current = { calls: Math.max(info.current.calls, gl.info.render.calls), triangles: Math.max(info.current.triangles, gl.info.render.triangles) };
    if (t >= WARMUP_S + MEASURE_S) {
      done.current = true;
      const f = [...frames.current].sort((a, b) => a - b), mean = f.reduce((a, b) => a + b, 0) / f.length;
      const p95 = f[Math.floor(f.length * 0.95)], worst = f.slice(Math.floor(f.length * 0.99));
      onDone({ fps: +(1000 / mean).toFixed(1), fps_1pct_low: +(1000 / (worst.reduce((a, b) => a + b, 0) / worst.length)).toFixed(1),
               frame_ms_p95: +p95.toFixed(1), ...info.current });
    }
  });
  return null;
}

function OneRun({ script, manifest, sceneIndex, quality, onDone }: {
  script: Script; manifest: Manifest; sceneIndex: number; quality: Quality; onDone: (r: Run) => void;
}) {
  const scene = script.scenes[sceneIndex];
  const look = useMemo(() => lookOf(script.theme), [script.theme]);
  const store = useMemo(() => new SceneStore(), []), bus = useMemo(() => new EventBus(), []);
  const start = useRef(performance.now()), readyAt = useRef(0);
  const dpr = Math.min(devicePixelRatio, maxDpr[quality]);
  return (
    <Canvas dpr={dpr} camera={{ fov: 50, near: 0.1, far: 500, position: [0, 1.6, 4.5] }} gl={{ antialias: quality !== "low" }}>
      <color attach="background" args={[look.background]} />
      <fog attach="fog" args={[look.background, 8, 22]} />
      <ambientLight color={look.ambient.color} intensity={look.ambient.intensity} />
      <directionalLight color={look.sun.color} intensity={look.sun.intensity} position={look.sun.position} />
      <StyleContext.Provider value={{ style: script.theme.style, look }}>
        <SceneView scene={scene} store={store} bus={bus} look={look} style={script.theme.style} quality={quality} manifest={manifest}
                   debug={false} onReady={() => { readyAt.current = performance.now(); return runTimeline(scene, bus, store, () => {}); }} />
      </StyleContext.Provider>
      <Meter onDone={(m) => onDone({ scene: scene.id, quality, dpr, ready_ms: Math.round(readyAt.current - start.current), ...m })} />
    </Canvas>
  );
}

function Probe({ script, manifest }: { script: Script; manifest: Manifest }) {
  const plan = useMemo(() => script.scenes.flatMap((_, i) => QUALITIES.map((q) => ({ i, q }))), [script]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [saved, setSaved] = useState<string | null>(null);
  const step = plan[runs.length];
  useEffect(() => {
    if (step) return;
    const report = { probe: 1, at: new Date().toISOString(), label: params.get("label") ?? "", device: device(),
                     load: bytesLoaded(), runs };
    (window as any).__probe = report;
    fetch("probe-results", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(report) })
      .then((r) => setSaved(r.ok ? "saved on the computer (var/probes/)" : `not saved (${r.status})`))
      .catch(() => setSaved("not saved: copy the results below"));
  }, [step]);
  return (
    <>
      {step && <div className="probe-stage"><OneRun key={runs.length} script={script} manifest={manifest} sceneIndex={step.i}
                                                    quality={step.q} onDone={(r) => setRuns((xs) => [...xs, r])} /></div>}
      <div className="probe-panel">
        <b>{step ? `Measuring ${script.scenes[step.i].id} · ${step.q} (${runs.length + 1}/${plan.length})…` : `Done. ${saved ?? "saving…"}`}</b>
        <table><thead><tr><th>scene</th><th>quality</th><th>fps</th><th>1% low</th><th>p95 ms</th><th>calls</th><th>tris</th></tr></thead>
          <tbody>{runs.map((r, k) => (
            <tr key={k} className={r.fps < 30 ? "bad" : ""}><td>{r.scene}</td><td>{r.quality}</td><td>{r.fps}</td><td>{r.fps_1pct_low}</td>
              <td>{r.frame_ms_p95}</td><td>{r.calls}</td><td>{Math.round(r.triangles / 1000)}k</td></tr>))}</tbody></table>
        {!step && <pre data-testid="probe-json">{JSON.stringify((window as any).__probe ?? {}, null, 1).slice(0, 4000)}</pre>}
      </div>
    </>
  );
}

async function main() {
  const root = createRoot(document.getElementById("root")!);
  if (!webglAvailable()) return root.render(<p className="probe-panel">No WebGL on this device: gifts open as the 2D story version.</p>);
  const [script, manifest] = await Promise.all([fetch("gift/scene.json").then((r) => r.json()), fetch("gift/manifest.json").then((r) => r.json())]);
  root.render(<Probe script={script} manifest={manifest} />);
}
main();
