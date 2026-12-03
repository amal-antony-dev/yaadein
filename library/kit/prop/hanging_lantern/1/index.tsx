// kit:prop/hanging_lantern@1: A warm amber lantern hanging by a hook with adjustable glow and pulse animations.
// Built by an Author (author_attempts 158, judge 4/5), approved into the kit by the curator.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

const COLORS = { amber: "#ffb74d", red: "#e57373", green: "#81c784" } as const;

export default function Lantern({ params, animation, highlighted }: PropProps<{ color?: "amber" | "red" | "green"; glow?: "steady" | "soft"; interaction?: string }>) {
  const col = COLORS[params.color ?? "amber"];
  const lightRef = useRef<THREE.PointLight>(null);
  const bulbRef = useRef<THREE.MeshBasicMaterial>(null);
  const haloRef = useRef<THREE.Mesh>(null);
  const groupRef = useRef<THREE.Group>(null);
  const animState = useRef<{ name: string; key: number; time: number } | null>(null);

  useFrame(({ clock }) => {
    const t = clock.elapsedTime;
    if (animation && animState.current?.key !== animation.key) {
      animState.current = { name: animation.name, key: animation.key, time: t };
    }
    const elapsed = animState.current ? t - animState.current.time : 0;
    let boost = 1;
    const animName = animState.current?.name;
    if (animName === "brighten") boost = 2.0 + Math.min(3.0, elapsed * 3);
    else if (animName === "pulse") boost = 1.5 + 1.2 * Math.sin(elapsed * 8);
    else if (animName === "glow") boost = 1.8 + 0.8 * Math.sin(elapsed * 5);
    const bob = highlighted ? Math.sin(t * 4) * 0.02 : 0;
    if (groupRef.current) groupRef.current.position.y = 0.4 + bob;
    const flicker = params.glow === "soft" ? 0.85 + 0.15 * Math.sin(t * 10) : 1;
    const intensity = 3 * boost * flicker;
    if (lightRef.current) lightRef.current.intensity = intensity;
    if (bulbRef.current) bulbRef.current.color.set(col).multiplyScalar(0.5 + 0.5 * intensity);
    if (haloRef.current) {
      haloRef.current.scale.setScalar(0.7 + 0.3 * intensity);
      const mat = haloRef.current.material as THREE.MeshBasicMaterial;
      if (mat) mat.opacity = Math.min(0.6, 0.1 + 0.1 * intensity);
    }
  });

  return (
    <group ref={groupRef} position={[0, 0.4, 0]} scale={0.7}>
      <mesh position={[0, 0.2, 0]}><cylinderGeometry args={[0.01, 0.01, 0.15, 8]} /><StyledMaterial role="metal" /></mesh>
      <group position={[0, 0, 0]}>
        <mesh position={[0, -0.05, 0]}><cylinderGeometry args={[0.08, 0.1, 0.03, 8]} /><StyledMaterial role="metal" /></mesh>
        {[-1, 0, 1, 2].map((i) => {
          const a = (i * Math.PI) / 2;
          return (
            <mesh key={i} position={[Math.sin(a) * 0.06, -0.12, Math.cos(a) * 0.06]} rotation-y={a}>
              <boxGeometry args={[0.015, 0.12, 0.015]} />
              <StyledMaterial role="metal" />
            </mesh>
          );
        })}
        <mesh position={[0, -0.12, 0]}>
          <cylinderGeometry args={[0.06, 0.06, 0.12, 8, 1, true]} />
          <StyledMaterial role="glass" opacity={0.3} />
        </mesh>
        <mesh position={[0, -0.19, 0]}><cylinderGeometry args={[0.08, 0.08, 0.03, 8]} /><StyledMaterial role="metal" /></mesh>
        <mesh position={[0, -0.12, 0]}>
          <sphereGeometry args={[0.03, 12, 8]} />
          <meshBasicMaterial ref={bulbRef} color={col} toneMapped={false} />
        </mesh>
        <mesh ref={haloRef} position={[0, -0.12, 0]}>
          <sphereGeometry args={[0.1, 12, 8]} />
          <meshBasicMaterial color={col} transparent opacity={0.2} depthWrite={false} toneMapped={false} />
        </mesh>
        <pointLight ref={lightRef} position={[0, -0.12, 0]} color={col} intensity={3} distance={3} decay={1.5} />
      </group>
    </group>
  );
}