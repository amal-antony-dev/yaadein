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
  const { camera, size } = useThree();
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

  // where an effect cue's target is: an anchor, or a prop (a little above its anchor)
  const targetOf = (name?: string) => {
    if (!name) return new THREE.Vector3(0, 1, -1);
    const a = anchors.get(name);
    if (a) return a.clone();
    const p = scene.props?.find((x) => x.id === name);
    const at = p && anchors.get(p.at);
    return at ? at.clone().add(new THREE.Vector3(...(p!.offset ?? [0, 0, 0]))).add(new THREE.Vector3(0, 0.25, 0)) : new THREE.Vector3(0, 1, -1);
  };

  // test hook: where a prop is on screen right now, so automated play-throughs click it like a person would
  useEffect(() => {
    const hook = (window as any).__yaadein;
    if (!hook || !ready) return;
    hook.propScreen = (id: string) => {
      const p = scene.props?.find((x) => x.id === id);
      const at = p && anchors.get(p.at);
      if (!at) return null;
      const v = at.clone().add(new THREE.Vector3(...(p!.offset ?? [0, 0, 0]))).add(new THREE.Vector3(0, 0.06, 0)).project(camera);
      return { x: ((v.x + 1) / 2) * size.width, y: ((1 - v.y) / 2) * size.height };
    };
  }, [ready, camera, size, scene, anchors]);

  return (
    <AnchorContext.Provider value={anchors}>
      <Suspense fallback={null}>
        {env.component
          ? <env.component {...base} params={scene.environment.params ?? {}} seed={scene.id} />
          : <PlaceholderEnv entry={env} look={look} debug={debug} />}
      </Suspense>
      {debug && ready && <AnchorLabels anchors={anchors} />}
      {ready && (scene.props ?? []).map((p) => {
        const at = anchors.get(p.at)!.clone().add(new THREE.Vector3(...(p.offset ?? [0, 0, 0])));
        return (
          <group key={p.id} position={at}>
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
        <Html key={t.id} center position={anchors.get(t.on)}>
          <p className={`text text-${kitName(t.style)}`} data-testid={`text-${t.id}`}>{manifest.editables[t.id]?.value}</p>
        </Html>
      ))}
      {ready && <CameraDirector move={state.camera} anchors={anchors} bus={bus} />}
    </AnchorContext.Provider>
  );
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
