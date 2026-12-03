// kit:prop/potted_shrub@1: A small fragrant jasmine plant in a ceramic pot that releases floating jasmine petals when tapped.
// Built by an Author (author_attempts 41, judge 4/5), approved into the kit by the curator.
import { useFrame } from "@react-three/fiber";
import { useRef, useMemo, useState } from "react";
import * as THREE from "three";
import { StyledMaterial, rng, softDot, type PropProps } from "@yaadein/runtime";

const DENS = { low: 8, medium: 16, high: 26 } as const;

export default function JasminePlant({ params, animation, highlighted }: PropProps<{
  pot_color?: "white" | "terracotta" | "teal";
  petal_density?: "low" | "medium" | "high";
}>) {
  const count = DENS[params.petal_density ?? "medium"];

  const group = useRef<THREE.Group>(null);
  const [burstKey, setBurstKey] = useState(0);
  const lastKey = useRef<number | null>(null);
  const startedAt = useRef(0);

  if (animation?.name === "petal_release" && lastKey.current !== animation.key) {
    lastKey.current = animation.key;
    setBurstKey((k) => k + 1);
  }

  const petals = useMemo(() => {
    const r = rng("jasmine_petals" + burstKey);
    return Array.from({ length: count }, () => ({
      x: (r() - 0.5) * 0.14,
      y: 0.28 + r() * 0.1,
      z: (r() - 0.5) * 0.14,
      vx: (r() - 0.5) * 0.3,
      vy: 0.2 + r() * 0.25,
      vz: (r() - 0.5) * 0.3,
      phase: r() * Math.PI * 2,
      scale: 0.03 + r() * 0.02,
    }));
  }, [count, burstKey]);

  const petalRefs = useRef<THREE.Sprite[]>([]);
  const dot = useMemo(() => softDot(), []);

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;
    if (group.current) {
      const bob = highlighted ? 0.015 * Math.sin(now * 3) : 0;
      group.current.position.y = bob;
    }
    const age = now - startedAt.current;
    const active = burstKey > 0 && age < 4.5;
    for (let i = 0; i < petalRefs.current.length; i++) {
      const s = petalRefs.current[i];
      if (!s) continue;
      if (!active) { s.visible = false; continue; }
      const p = petals[i];
      const t = age;
      s.position.set(p.x + p.vx * t, p.y + p.vy * t - 0.5 * 0.45 * t * t, p.z + p.vz * t);
      s.visible = s.position.y >= 0;
      const m = s.material as THREE.SpriteMaterial;
      m.opacity = Math.max(0, 1 - t / 4.5);
      s.scale.setScalar(p.scale * (1 + 0.2 * Math.sin(p.phase + t * 4)));
    }
  });

  const prevBurst = useRef(burstKey);
  if (prevBurst.current !== burstKey && burstKey > 0) {
    startedAt.current = performance.now() / 1000;
    prevBurst.current = burstKey;
  }

  return (
    <group ref={group}>
      {/* pot base */}
      <mesh position={[0, 0.07, 0]}>
        <cylinderGeometry args={[0.08, 0.055, 0.14, 12]} />
        <StyledMaterial role="accent" />
      </mesh>
      <mesh position={[0, 0.14, 0]}>
        <cylinderGeometry args={[0.09, 0.08, 0.02, 12]} />
        <StyledMaterial role="accent" />
      </mesh>
      <mesh position={[0, 0.145, 0]}>
        <cylinderGeometry args={[0.075, 0.075, 0.01, 12]} />
        <StyledMaterial role="wood" />
      </mesh>

      {/* main woody stem */}
      <mesh position={[0, 0.2, 0]}>
        <cylinderGeometry args={[0.008, 0.012, 0.12, 6]} />
        <StyledMaterial role="wood" />
      </mesh>

      {/* natural clustered foliage clumps */}
      {[ 
        [0, 0.28, 0, 0.07, 0.07, 0.07],
        [0.04, 0.24, 0.03, 0.05, 0.05, 0.05],
        [-0.04, 0.25, -0.03, 0.05, 0.05, 0.05],
        [0.03, 0.23, -0.04, 0.045, 0.045, 0.045],
        [-0.03, 0.26, 0.04, 0.045, 0.045, 0.045]
      ].map((pos, i) => (
        <mesh key={i} position={[pos[0], pos[1], pos[2]]}>
          <sphereGeometry args={[pos[3], 7, 6]} />
          <StyledMaterial role="plant" />
        </mesh>
      ))}

      {/* distinct cluster of white jasmine flowers */}
      {[
        [0, 0.32, 0.02],
        [0.03, 0.28, 0.04],
        [-0.03, 0.3, -0.03],
        [0.04, 0.26, -0.02],
        [-0.02, 0.27, 0.03],
        [0, 0.25, 0.05],
        [0.02, 0.33, -0.01],
        [-0.04, 0.31, 0.01]
      ].map((pos, i) => (
        <group key={i} position={[pos[0], pos[1], pos[2]]}>
          <mesh>
            <sphereGeometry args={[0.012, 6, 6]} />
            <StyledMaterial role="text" />
          </mesh>
          <mesh position={[0, 0.01, 0]}>
            <sphereGeometry args={[0.005, 4, 4]} />
            <StyledMaterial role="accent" />
          </mesh>
        </group>
      ))}

      {/* floating petals */}
      {petals.map((p, i) => (
        <sprite
          key={i}
          ref={(el) => { if (el) petalRefs.current[i] = el; }}
          position={[p.x, p.y, p.z]}
          visible={false}
        >
          <spriteMaterial map={dot} transparent opacity={0.9} depthWrite={false} color="#fff8e8" />
        </sprite>
      ))}
    </group>
  );
}