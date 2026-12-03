// kit:prop/fruit_bowl@1: A small wooden bowl filled with fresh mango pieces.
// Built by an Author (author_attempts 157, judge 4/5), approved into the kit by the curator.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

export default function MangoBowl({ params, animation, highlighted }: PropProps<{ slice_style?: "cubes" | "wedges" }>) {
  const group = useRef<THREE.Group>(null);
  const started = useRef<{ key: number; t: number } | null>(null);

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;
    if (animation?.name === "wiggle" && started.current?.key !== animation.key) {
      started.current = { key: animation.key, t: now };
    }
    const t = started.current ? Math.min(1, (now - started.current.t) / 1) : 0;
    const k = Math.sin(t * Math.PI * 4) * (1 - t);
    const breathe = highlighted && !started.current ? 0.05 * Math.sin(now * 4) : 0;

    if (group.current) {
      group.current.rotation.z = k * 0.2;
      group.current.position.y = breathe;
    }
  });

  const mangoCount = 12;
  const isCubes = (params.slice_style ?? "cubes") === "cubes";

  return (
    <group ref={group}>
      <mesh position={[0, 0.03, 0]}>
        <cylinderGeometry args={[0.12, 0.08, 0.06, 6]} />
        <StyledMaterial role="wood" />
      </mesh>
      <mesh position={[0, 0.062, 0]} rotation={[-Math.PI / 2, 0, 0]}>
        <circleGeometry args={[0.11, 6]} />
        <StyledMaterial role="wood" emissive={0.1} />
      </mesh>
      {Array.from({ length: mangoCount }).map((_, i) => {
        const angle = (i / mangoCount) * Math.PI * 2 + i;
        const r = 0.03 + (i % 3) * 0.025;
        const x = Math.cos(angle) * r;
        const z = Math.sin(angle) * r;
        const y = 0.06 + (i % 2) * 0.025;
        return (
          <mesh key={i} position={[x, y, z]} rotation={[i, i * 0.5, i]}>
            {isCubes ? (
              <boxGeometry args={[0.035, 0.025, 0.03]} />
            ) : (
              <coneGeometry args={[0.02, 0.04, 4]} />
            )}
            <StyledMaterial role="accent" emissive={0.2} />
          </mesh>
        );
      })}
    </group>
  );
}