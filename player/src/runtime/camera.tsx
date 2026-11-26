// Plays the script's camera moves between anchors (stand-in implementations of the kit's camera components:
// dolly, slow_push, orbit, rise_reveal). Deterministic: positions come from anchors, timing from the script.
import { useThree } from "@react-three/fiber";
import gsap from "gsap";
import { useEffect } from "react";
import * as THREE from "three";
import type { AnchorRegistry } from "./anchors";
import type { CameraMove, EventBus } from "./sceneState";
import type { AnchorMeta } from "./types";
import { kitName } from "./types";

const up = new THREE.Vector3(0, 1, 0);

/** Before any camera cue: stand at the environment's first viewpoint, looking at its first point (or ahead). */
export function initialView(anchors: AnchorRegistry, camera: THREE.Camera, declared: Record<string, AnchorMeta>) {
  const first = (kind: string) => Object.keys(declared).find((n) => declared[n].kind === kind);
  const vp = anchors.get(first("viewpoint") ?? "") ?? new THREE.Vector3(0, 1.6, 4.5);
  const look = anchors.get(first("point") ?? "") ?? new THREE.Vector3(0, 1, -1);
  camera.position.copy(vp);
  camera.lookAt(look);
}

export function CameraDirector({ move, anchors, bus }: { move: CameraMove | null; anchors: AnchorRegistry; bus: EventBus }) {
  const { camera } = useThree();
  useEffect(() => {
    if (!move) return;
    const { cue } = move;
    const kind = kitName(cue.use!);
    const at = (n?: string) => (n ? anchors.get(n)?.clone() : undefined);
    const target = at(cue.to) ?? at(cue.around) ?? new THREE.Vector3(0, 1, -1);
    const start = at(cue.from) ?? camera.position.clone();
    const startLook = target.clone();
    const state = { t: 0 };
    let path: (t: number) => { pos: THREE.Vector3; look: THREE.Vector3 };

    if (kind === "orbit") {
      // circle close enough to stay inside small places (a balcony, a room), easing in from wherever the camera is
      const flat = camera.position.clone().sub(target).setY(0);
      const r0 = flat.length(), h0 = camera.position.y;
      const radius = THREE.MathUtils.clamp(r0, 1.5, 1.9), height = target.y + 0.75;
      const a0 = Math.atan2(flat.x, flat.z);
      const sweep = THREE.MathUtils.degToRad(cue.degrees ?? 40);
      path = (t) => {
        const k = Math.min(1, t * 2.5), e = k * k * (3 - 2 * k);
        const r = THREE.MathUtils.lerp(r0, radius, e), y = THREE.MathUtils.lerp(h0, height, e), a = a0 + sweep * t;
        return { pos: new THREE.Vector3(target.x + Math.sin(a) * r, y, target.z + Math.cos(a) * r), look: target };
      };
    } else {
      // a component can frame its own spots: a viewpoint anchor "<spot>.view" is where the camera ends up
      const framed = cue.to ? anchors.get(`${cue.to}.view`)?.clone() : undefined;
      const away = start.clone().sub(target).setY(0).normalize();
      const distance = kind === "slow_push" ? 2.4 : kind === "rise_reveal" ? 3.2 : 1.6;
      const lift = kind === "rise_reveal" ? 1.4 : 0.45;
      const end = framed ?? target.clone().add(away.multiplyScalar(distance)).add(up.clone().multiplyScalar(lift));
      const from = kind === "rise_reveal" ? start.clone().setY(Math.max(0.6, start.y - 0.8)) : start;
      path = (t) => ({ pos: from.clone().lerp(end, t), look: startLook.clone().lerp(target, t) });
    }

    const step = () => { const { pos, look } = path(state.t); camera.position.copy(pos); camera.lookAt(look); };
    step();
    const tween = gsap.to(state, { t: 1, duration: cue.seconds ?? 5, ease: "power2.inOut", onUpdate: step,
                                   onComplete: () => bus.emit("camera_done") });
    return () => { tween.kill(); };
  }, [move?.key]);
  return null;
}
