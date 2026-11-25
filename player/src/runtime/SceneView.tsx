// Renders one scene inside the canvas: its environment (which registers anchors), props on anchors, scene-wide
// effects, effect cues, anchored texts and the camera. Taps and holds on props become scene events.
import { Html } from "@react-three/drei";
import { useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { PlaceholderEnv, PlaceholderGlow, PlaceholderParticles, PlaceholderProp } from "../kit/placeholders";
import { registry } from "../kit/registry.generated";
import { AnchorContext, AnchorRegistry } from "./anchors";
import { CameraDirector, initialView } from "./camera";
import type { Quality } from "./quality";
import { useSceneState, type EventBus, type SceneStore } from "./sceneState";
import type { Look } from "./theme";
import type { Manifest, Scene } from "./types";
import { kitName } from "./types";

const HOLD_MS = 700;
const SCREEN = /^screen\./;

export function SceneView({ scene, store, bus, look, quality, manifest, debug, onReady }: {
  scene: Scene; store: SceneStore; bus: EventBus; look: Look; quality: Quality; manifest: Manifest;
  debug: boolean; onReady: () => () => void;
}) {
  const anchors = useMemo(() => new AnchorRegistry(), [scene.id]);
  const state = useSceneState(store);
  const { camera, size } = useThree();
  const env = registry[scene.environment.use];
  const [ready, setReady] = useState(false);

  // the scene starts once its environment has registered every anchor it declares
  useEffect(() => {
    const check = () => {
      if (!ready && Object.keys(env.anchors).every((n) => anchors.has(n))) {
        initialView(anchors, camera);
        setReady(true);
      }
    };
    check();
    return anchors.onChange(check);
  }, [anchors, env, ready]);
  useEffect(() => (ready ? onReady() : undefined), [ready]);   // onReady starts the timeline; its cleanup stops timers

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

  const holdTimer = useRef<number | undefined>(undefined);
  const held = useRef(false);
  const down = (id: string) => {
    held.current = false;
    holdTimer.current = window.setTimeout(() => { held.current = true; bus.emit(`hold:${id}`); }, HOLD_MS);
  };
  const upHandler = (id: string) => { clearTimeout(holdTimer.current); if (!held.current) bus.emit(`tap:${id}`); };

  return (
    <AnchorContext.Provider value={anchors}>
      <PlaceholderEnv entry={env} look={look} debug={debug} />
      {ready && (scene.props ?? []).map((p) => {
        const at = anchors.get(p.at)!.clone().add(new THREE.Vector3(...(p.offset ?? [0, 0, 0])));
        return (
          <group key={p.id} position={at}>
            <PlaceholderProp name={p.id} entry={registry[p.use]} look={look} animation={state.animations[p.id]}
                             hint={state.hints[p.id]} onPointerDown={() => down(p.id)} onPointerUp={() => upHandler(p.id)} />
          </group>
        );
      })}
      {(scene.effects ?? []).map((e, i) => (
        <PlaceholderParticles key={i} seed={`${scene.id}:${i}`} density={e.params?.density as string} quality={quality}
                              color={kitName(e.use) === "fireflies" ? "#fff3a0" : look.text} />
      ))}
      {ready && state.effects.map(({ cue, key }) => (
        <PlaceholderGlow key={key} at={anchors.get(cue.target ?? "")?.clone() ?? new THREE.Vector3(0, 1, -1)}
                         color={look.accent} onDone={() => bus.emit("effect_done")} />
      ))}
      {ready && state.texts.filter((t) => !SCREEN.test(t.on)).map((t) => (
        <Html key={t.id} center position={anchors.get(t.on)}>
          <p className={`text text-${kitName(t.style)}`} data-testid={`text-${t.id}`}>{manifest.editables[t.id]?.value}</p>
        </Html>
      ))}
      {ready && <CameraDirector move={state.camera} anchors={anchors} bus={bus} />}
    </AnchorContext.Provider>
  );
}
