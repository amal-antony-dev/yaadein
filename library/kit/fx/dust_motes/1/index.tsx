// kit:fx/dust_motes@1: soft motes of dust drifting slowly in the light, around wherever the camera looks.
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { particleScale, rng, softDot, wrapAroundView, type FxProps } from "@yaadein/runtime";

const COUNT = { low: 60, medium: 120, high: 200 } as const;
const BOX: [number, number, number] = [5, 3, 5];

export default function DustMotes({ params, quality, seed, look }: FxProps<{ density?: keyof typeof COUNT }>) {
  const count = Math.round(COUNT[params.density ?? "low"] * particleScale[quality]);
  const points = useRef<THREE.Points>(null);
  const [positions, drift] = useMemo(() => {
    const r = rng(`${seed}:dust`), p = new Float32Array(count * 3), d = new Float32Array(count);
    for (let i = 0; i < count; i++) { p.set([(r() - 0.5) * BOX[0], r() * BOX[1], (r() - 0.5) * BOX[2]], i * 3); d[i] = r() * Math.PI * 2; }
    return [p, d];
  }, [seed, count]);
  useFrame(({ camera, clock }, dt) => {
    const pos = points.current?.geometry.attributes.position as THREE.BufferAttribute | undefined;
    if (!pos) return;
    const t = clock.elapsedTime;
    for (let i = 0; i < count; i++) {
      pos.setXYZ(i, pos.getX(i) + Math.sin(t * 0.3 + drift[i]) * dt * 0.05, pos.getY(i) - dt * 0.02 + Math.cos(t * 0.4 + drift[i]) * dt * 0.03,
                 pos.getZ(i) + Math.cos(t * 0.25 + drift[i]) * dt * 0.05);
    }
    wrapAroundView(pos, camera, BOX, 2);
    pos.needsUpdate = true;
  });
  return (
    <points ref={points} frustumCulled={false}>
      <bufferGeometry><bufferAttribute attach="attributes-position" args={[positions, 3]} /></bufferGeometry>
      <pointsMaterial map={softDot()} size={0.035} color={new THREE.Color(look.text).lerp(new THREE.Color("#ffe2b0"), 0.5)}
                      transparent opacity={0.55} depthWrite={false} sizeAttenuation />
    </points>
  );
}
