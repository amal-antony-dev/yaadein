// Plays the script's camera moves between anchors (stand-in implementations of the kit's camera components:
// dolly, slow_push, orbit, rise_reveal). Deterministic: positions come from anchors, timing from the script.
import { useThree } from "@react-three/fiber";
import gsap from "gsap";
import { useEffect } from "react";
import * as THREE from "three";
import type { AnchorRegistry } from "./anchors";
import type { CameraMove, EventBus } from "./sceneState";
import { kitName } from "./types";

const up = new THREE.Vector3(0, 1, 0);

export function initialView(anchors: AnchorRegistry, camera: THREE.Camera) {
  const vp = anchors.names().map((n) => anchors.get(n)!).find((p) => p.y > 1.2) ?? new THREE.Vector3(0, 1.6, 4.5);
  camera.position.copy(vp);
  camera.lookAt(0, 1, -1);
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
      const radius = Math.max(2.2, camera.position.distanceTo(target));
      const height = target.y + 0.9;
      const a0 = Math.atan2(camera.position.x - target.x, camera.position.z - target.z);
      const sweep = THREE.MathUtils.degToRad(cue.degrees ?? 40);
      path = (t) => ({
        pos: new THREE.Vector3(target.x + Math.sin(a0 + sweep * t) * radius, height, target.z + Math.cos(a0 + sweep * t) * radius),
        look: target,
      });
    } else {
      const away = start.clone().sub(target).setY(0).normalize();
      const distance = kind === "slow_push" ? 2.4 : kind === "rise_reveal" ? 3.2 : 1.6;
      const lift = kind === "rise_reveal" ? 1.4 : 0.45;
      const end = target.clone().add(away.multiplyScalar(distance)).add(up.clone().multiplyScalar(lift));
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
