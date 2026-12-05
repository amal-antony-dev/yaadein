// Renders one scene inside the canvas: its environment (which registers anchors), props on anchors, scene-wide
// effects, effect cues, anchored texts and the camera. Taps and holds on props become scene events.
import { Html } from "@react-three/drei";
import { useThree } from "@react-three/fiber";
import { Suspense, useEffect, useMemo, useState } from "react";
import * as THREE from "three";
import { PlaceholderEnv, PlaceholderGlow, PlaceholderParticles, PlaceholderProp } from "../kit/placeholders";
import { registry } from "../kit/registry.generated";
import { AnchorContext, AnchorRegistry } from "./anchors";
import { CameraDirector, initialView } from "./camera";
import { Interactive } from "./Interactive";
import type { Quality } from "./quality";
import { useSceneState, type EventBus, type SceneStore } from "./sceneState";
import type { Look } from "./theme";
import type { Manifest, Scene } from "./types";
import { kitName } from "./types";

const SCREEN = /^screen\./;

export function SceneView({ scene, store, bus, look, style, quality, manifest, debug, onReady }: {
  scene: Scene; store: SceneStore; bus: EventBus; look: Look; style: string; quality: Quality; manifest: Manifest;
  debug: boolean; onReady: () => () => void;
}) {
  const base = { look, style, quality };
  const anchors = useMemo(() => new AnchorRegistry(), [scene.id]);
  const state = useSceneState(store);
  const { camera, size, scene: world } = useThree();
  const env = registry[scene.environment.use];
  const [ready, setReady] = useState(false);

  // the scene starts once its environment has registered every anchor it declares
  useEffect(() => {
    const check = () => {
      if (!ready && Object.keys(env.anchors).every((n) => anchors.has(n))) {
        initialView(anchors, camera, env.anchors);
        setReady(true);
      }
    };
    check();
    return anchors.onChange(check);
  }, [anchors, env, ready]);
  useEffect(() => (ready ? onReady() : undefined), [ready]);   // onReady starts the timeline; its cleanup stops timers

  // where each prop stands: its anchor plus its offset. Props sharing a surface without offsets of their own are
  // spread side by side (otherwise they'd stand in one spot, the last hiding the first): across the line of sight
  // from where the scene's camera starts, so they stand next to each other as the recipient sees them, not in a row
  // one behind the other
  const offsets = useMemo(() => {
    const out = new Map<string, THREE.Vector3>(), groups = new Map<string, string[]>();
    for (const p of scene.props ?? []) {
      if (p.offset) out.set(p.id, new THREE.Vector3(...p.offset));
      else groups.set(p.at, [...(groups.get(p.at) ?? []), p.id]);
    }
    const cam = scene.timeline.find((c) => c.do === "camera");
    const eye = cam?.from ? anchors.get(cam.from) : undefined;
    for (const [at, ids] of groups) {
      const n = ids.length, spot = anchors.get(at);
      if (n < 2 || !spot) { ids.forEach((id) => out.set(id, new THREE.Vector3())); continue; }
      const size = env.anchors[at]?.size ?? [0.4, 0.4];
      const look = eye ? spot.clone().sub(eye).setY(0) : new THREE.Vector3(0, 0, -1);
      if (look.lengthSq() < 1e-6) look.set(0, 0, -1);
      const side = new THREE.Vector3(-look.z, 0, look.x).normalize();
      // the room across that line within the surface's box (its width along x, its depth along z)
      const room = 1 / Math.max(Math.abs(side.x) / size[0], Math.abs(side.z) / size[1]);
      ids.forEach((id, i) => out.set(id, side.clone().multiplyScalar((i - (n - 1) / 2) * (room / n))));
    }
    return out;
  }, [scene, env, anchors, ready]);
  const placeOf = (id: string) => {
    const p = scene.props?.find((x) => x.id === id);
    const at = p && anchors.get(p.at);
    return at ? at.clone().add(offsets.get(id) ?? new THREE.Vector3()) : undefined;
  };

  // where an effect cue's target is: an anchor, or a prop (a little above its anchor)
  const targetOf = (name?: string) => {
    if (!name) return new THREE.Vector3(0, 1, -1);
    const a = anchors.get(name);
    if (a) return a.clone();
    const at = placeOf(name);
    return at ? at.add(new THREE.Vector3(0, 0.25, 0)) : new THREE.Vector3(0, 1, -1);
  };

  // test hook: where a prop is on screen right now, so automated play-throughs click it like a person would
  useEffect(() => {
    const hook = (window as any).__yaadein;
    if (!hook || !ready) return;
    hook.propScreen = (id: string) => {
      const p = scene.props?.find((x) => x.id === id);
      const at = p && placeOf(p.id);
      if (!at) return null;
      const v = at.add(new THREE.Vector3(0, 0.06, 0)).project(camera);
      return { x: ((v.x + 1) / 2) * size.width, y: ((1 - v.y) / 2) * size.height };
    };
    // how a prop is framed right now (the builder's verifier): of 9 points on its bounding box (centre and corners
    // pulled 15% inwards), how many are on screen, and how many are on screen AND not hidden behind something else;
    // and how tall it looks, as a share of the screen height
    hook.propView = (id: string) => {
      const group = world.getObjectByName(`prop:${id}`);
      if (!group) return null;
      const box = new THREE.Box3();
      group.traverse((o) => {
        const m = o as THREE.Mesh;
        if (m.isMesh && !o.name.startsWith("hit:") && o.visible) box.expandByObject(o);
      });
      if (box.isEmpty()) return null;
      const centre = box.getCenter(new THREE.Vector3()), half = box.getSize(new THREE.Vector3()).multiplyScalar(0.5 * 0.85);
      const points = [centre.clone()];
      for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const sz of [-1, 1])
        points.push(centre.clone().add(new THREE.Vector3(sx * half.x, sy * half.y, sz * half.z)));
      const ray = new THREE.Raycaster(), eye = camera.getWorldPosition(new THREE.Vector3());
      ray.camera = camera;   // sprites need it
      const inside = (o: THREE.Object3D) => { for (let x: THREE.Object3D | null = o; x; x = x.parent) if (x === group) return true; return false; };
      const solid = (o: THREE.Object3D) => {
        const m = o as THREE.Mesh;
        if (!m.isMesh || o.name.startsWith("hit:") || !o.visible) return false;
        const mat = (Array.isArray(m.material) ? m.material[0] : m.material) as THREE.Material;
        return !mat || (mat.visible !== false && !(mat.transparent && mat.opacity < 0.5));
      };
      let onScreen = 0, seen = 0, top = Infinity, bottom = -Infinity;
      for (const p of points) {
        const v = p.clone().project(camera);
        const visible = v.z < 1 && Math.abs(v.x) <= 1 && Math.abs(v.y) <= 1;
        top = Math.min(top, v.y); bottom = Math.max(bottom, v.y);
        if (!visible) continue;
        onScreen++;
        const dir = p.clone().sub(eye), dist = dir.length();
        ray.set(eye, dir.normalize()); ray.far = dist;
        const hit = ray.intersectObjects(world.children, true).find((h) => solid(h.object));
        if (!hit || inside(hit.object) || hit.distance > dist - 0.05) seen++;
      }
      const c = centre.clone().project(camera);
      // clutter: of a 7 x 5 grid of rays across the view, the share that hit something much nearer than the prop
      // (a seat back, a pillar filling half the frame): the verifier's "cramped" check
      const near = eye.distanceTo(centre) * 0.6;
      let blocked = 0, rays = 0;
      for (let gx = 0; gx < 7; gx++) for (let gy = 0; gy < 5; gy++) {
        rays++;
        ray.setFromCamera(new THREE.Vector2(-0.9 + (gx * 1.8) / 6, -0.9 + (gy * 1.8) / 4), camera);
        ray.far = near;
        if (ray.intersectObjects(world.children, true).some((h) => solid(h.object) && !inside(h.object))) blocked++;
      }
      return { x: ((c.x + 1) / 2) * size.width, y: ((1 - c.y) / 2) * size.height, points: points.length, onScreen, seen,
               height: Math.max(0, bottom - top) / 2, clutter: blocked / rays };
    };
  }, [ready, camera, size, scene, anchors, world]);

  return (
    <AnchorContext.Provider value={anchors}>
      <Suspense fallback={null}>
        {env.component
          ? <env.component {...base} params={scene.environment.params ?? {}} seed={scene.id} />
          : <PlaceholderEnv entry={env} look={look} debug={debug} />}
      </Suspense>
      {debug && ready && <AnchorLabels anchors={anchors} />}
      {ready && (scene.props ?? []).map((p) => {
        const at = placeOf(p.id)!;
        return (
          <group key={p.id} name={`prop:${p.id}`} position={at}>
            <Interactive id={p.id} bus={bus} hint={state.hints[p.id]}>
              <Suspense fallback={null}>
                {registry[p.use].component
                  ? (() => { const C = registry[p.use].component!;
                      return <C {...base} params={p.params ?? {}} seed={`${scene.id}:${p.id}`}
                                animation={state.animations[p.id]} highlighted={!!state.hints[p.id]} />; })()
                  : <PlaceholderProp name={p.id} entry={registry[p.use]} look={look} animation={state.animations[p.id]}
                                     highlighted={!!state.hints[p.id]} />}
              </Suspense>
            </Interactive>
          </group>
        );
      })}
      {(scene.effects ?? []).map((e, i) => {
        const C = registry[e.use].component;
        return (
          <Suspense key={i} fallback={null}>
            {C ? <C {...base} params={e.params ?? {}} seed={`${scene.id}:fx${i}`} />
               : <PlaceholderParticles seed={`${scene.id}:${i}`} density={e.params?.density as string} quality={quality}
                                       color={kitName(e.use) === "fireflies" ? "#fff3a0" : look.text} />}
          </Suspense>
        );
      })}
      {ready && state.effects.map(({ cue, key }) => {
        const C = registry[cue.use ?? ""]?.component, at = targetOf(cue.target), seconds = cue.seconds ?? 2.5;
        return C
          ? <Suspense key={key} fallback={null}>
              <C {...base} params={cue.params ?? {}} seed={`${scene.id}:cue${key}`} at={at.toArray()} seconds={seconds} />
              <AfterSeconds seconds={seconds} onDone={() => bus.emit("effect_done")} />
            </Suspense>
          : <PlaceholderGlow key={key} at={at} color={look.accent} onDone={() => bus.emit("effect_done")} />;
      })}
      {ready && state.texts.filter((t) => !SCREEN.test(t.on)).map((t) => (
        <Html key={t.id} center position={anchors.get(t.on)} calculatePosition={onScreen}>
          <p className={`text anchored text-${kitName(t.style)}`} data-testid={`text-${t.id}`}>{manifest.editables[t.id]?.value}</p>
        </Html>
      ))}
      {ready && <CameraDirector move={state.camera} anchors={anchors} bus={bus} />}
    </AnchorContext.Provider>
  );
}

/** Where a text pinned to an anchor goes: at the anchor, but kept inside the screen (an anchor near the edge of a
 *  narrow phone would push a centred text off it). Pinned texts are at most ANCHORED_HALF*2 wide (styles.css). */
const ANCHORED_HALF = 176, EDGE = 12;
function onScreen(el: THREE.Object3D, camera: THREE.Camera, size: { width: number; height: number }) {
  const v = new THREE.Vector3().setFromMatrixPosition(el.matrixWorld).project(camera);
  const half = Math.min(ANCHORED_HALF, size.width * 0.42) + EDGE;
  const x = (v.x * 0.5 + 0.5) * size.width, y = (-v.y * 0.5 + 0.5) * size.height;
  return [THREE.MathUtils.clamp(x, half, size.width - half), THREE.MathUtils.clamp(y, 48, size.height - 48)];
}

/** ?debug: show every registered anchor's name where it is. */
function AnchorLabels({ anchors }: { anchors: AnchorRegistry }) {
  return <>{anchors.names().map((n) => <Html key={n} center position={anchors.get(n)} className="debug-anchor">{n}</Html>)}</>;
}

/** Calls onDone once, `seconds` after it mounts (the runtime, not the effect, decides when an effect cue is done). */
function AfterSeconds({ seconds, onDone }: { seconds: number; onDone: () => void }) {
  useEffect(() => { const t = window.setTimeout(onDone, seconds * 1000); return () => clearTimeout(t); }, []);
  return null;
}
