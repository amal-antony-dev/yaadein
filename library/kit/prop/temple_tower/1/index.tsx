// kit:prop/temple_tower@1: A low-poly stylised temple gateway silhouette that stands tall with warm glowing windows.
// Built by an Author (author_attempts 118, judge 4/5), approved into the kit by the curator.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

export default function TempleGopuram({ params, animation, highlighted, quality }: PropProps<{ tiers?: "three" | "five"; glow_color?: "amber" | "rose" }>) {
  const tierCount = params.tiers === "five" ? 5 : 3;
  const glow = params.glow_color === "rose" ? "#ff8ca1" : "#ffbd59";
  const groupRef = useRef<THREE.Group>(null);
  const lightRef = useRef<THREE.PointLight>(null);
  const matRef = useRef<THREE.MeshBasicMaterial>(null);
  const started = useRef<{ key: number; t: number; name: string } | null>(null);

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;
    if (animation && started.current?.key !== animation.key) {
      started.current = { key: animation.key, t: now, name: animation.name };
    }
    const anim = started.current;
    let intensityMult = 1;
    let bobY = 0;

    if (anim?.name === "illuminate") {
      const p = Math.min(1, (now - anim.t) / 1.2);
      intensityMult = 0.3 + 1.7 * (p * p * (3 - 2 * p));
    } else if (anim?.name === "pulse") {
      const p = ((now - anim.t) % 2) / 2;
      intensityMult = 1 + Math.sin(p * Math.PI * 2) * 0.8;
    }

    if (highlighted && !anim) {
      bobY = Math.sin(now * 3) * 0.02;
    }

    if (groupRef.current) groupRef.current.position.y = bobY;
    if (lightRef.current) lightRef.current.intensity = 1.5 * intensityMult;
    if (matRef.current) matRef.current.color.set(glow).multiplyScalar(intensityMult);
  });

  return (
    <group ref={groupRef}>
      <mesh position={[0, 0.1, 0]}>
        <boxGeometry args={[0.5, 0.2, 0.26]} />
        <StyledMaterial role="base" />
      </mesh>
      <mesh position={[0, 0.08, 0.01]}>
        <boxGeometry args={[0.16, 0.16, 0.28]} />
        <StyledMaterial role="accent" />
      </mesh>
      {Array.from({ length: tierCount }).map((_, i) => {
        const w = 0.44 - i * 0.06;
        const h = 0.14;
        const y = 0.25 + i * 0.12;
        return (
          <group key={i} position={[0, y, 0]}>
            <mesh>
              <boxGeometry args={[w, h, 0.22 - i * 0.02]} />
              <StyledMaterial role="wall" />
            </mesh>
            <mesh position={[0, 0, 0.11 - i * 0.01]}>
              <boxGeometry args={[w * 0.5, 0.05, 0.02]} />
              <meshBasicMaterial ref={i === 0 ? matRef : undefined} color={glow} toneMapped={false} />
            </mesh>
          </group>
        );
      })}
      <mesh position={[0, 0.25 + tierCount * 0.12 + 0.06, 0]}>
        <coneGeometry args={[0.22, 0.14, 4]} />
        <StyledMaterial role="accent" />
      </mesh>
      <pointLight ref={lightRef} position={[0, 0.3, 0.2]} color={glow} distance={quality === "low" ? 2 : 4} decay={2} />
    </group>
  );
}