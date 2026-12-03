// kit:prop/small_table@1: A rustic wooden table with natural planks supporting a perfectly proportioned warm cup of steaming chai.
// Built by an Author (author_attempts 174, judge 4/5), approved into the kit by the curator.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

export default function SmallWoodenTable({ animation, highlighted }: PropProps<{ surface?: "wood" | "dark"; polish?: "low" | "high" }>) {
  const group = useRef<THREE.Group>(null);
  const started = useRef<{ key: number; t: number } | null>(null);

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;
    if (animation?.name === "wobble" && started.current?.key !== animation.key) {
      started.current = { key: animation.key, t: now };
    }
    const elapsed = started.current ? now - started.current.t : 0;
    const active = elapsed < 1.5;
    const wobble = active ? Math.sin(elapsed * 18) * 0.15 * Math.exp(-elapsed * 1.5) : 0;
    const tilt = active ? Math.cos(elapsed * 14) * 0.1 * Math.exp(-elapsed * 1.5) : 0;
    const breathe = highlighted && !active ? Math.sin(now * 4) * 0.03 : 0;

    if (group.current) {
      group.current.rotation.z = wobble;
      group.current.rotation.x = tilt;
      group.current.position.y = Math.abs(breathe);
    }
  });

  return (
    <group ref={group}>
      {/* Table Top Planks (seamless join) */}
      <group position={[0, 0.42, 0]}>
        <mesh position={[-0.135, 0, 0]} castShadow receiveShadow><boxGeometry args={[0.27, 0.04, 0.55]} /><StyledMaterial role="wood" /></mesh>
        <mesh position={[0.135, 0, 0]} castShadow receiveShadow><boxGeometry args={[0.27, 0.04, 0.55]} /><StyledMaterial role="wood" /></mesh>
      </group>

      {/* Apron / Frame under top */}
      <mesh position={[0, 0.38, 0.26]}><boxGeometry args={[0.52, 0.04, 0.02]} /><StyledMaterial role="wood" /></mesh>
      <mesh position={[0, 0.38, -0.26]}><boxGeometry args={[0.52, 0.04, 0.02]} /><StyledMaterial role="wood" /></mesh>
      <mesh position={[0.26, 0.38, 0]}><boxGeometry args={[0.02, 0.04, 0.5]} /><StyledMaterial role="wood" /></mesh>
      <mesh position={[-0.26, 0.38, 0]}><boxGeometry args={[0.02, 0.04, 0.5]} /><StyledMaterial role="wood" /></mesh>

      {/* Sturdy Rustic Legs */}
      {[[-0.23, 0.18, -0.23], [0.23, 0.18, -0.23], [-0.23, 0.18, 0.23], [0.23, 0.18, 0.23]].map((pos, idx) => (
        <mesh key={idx} position={pos as [number, number, number]} rotation={[idx < 2 ? 0.08 : -0.08, 0, idx % 2 === 0 ? -0.08 : 0.08]} castShadow>
          <boxGeometry args={[0.06, 0.36, 0.06]} />
          <StyledMaterial role="wood" />
        </mesh>
      ))}

      {/* Well-proportioned Cup of Chai on the Table */}
      <group position={[0.1, 0.44, 0.05]}>
        {/* Saucer */}
        <mesh position={[0, 0.005, 0]}><cylinderGeometry args={[0.11, 0.08, 0.012, 16]} /><StyledMaterial role="accent" /></mesh>
        {/* Cup */}
        <mesh position={[0, 0.05, 0]}><cylinderGeometry args={[0.065, 0.048, 0.075, 16]} /><StyledMaterial role="glass" /></mesh>
        {/* Chai Liquid */}
        <mesh position={[0, 0.06, 0]}><cylinderGeometry args={[0.058, 0.044, 0.045, 16]} /><meshBasicMaterial color="#8B4513" /></mesh>
        {/* Handle */}
        <mesh position={[0.062, 0.05, 0]} rotation={[0, 0, Math.PI / 2]}><torusGeometry args={[0.022, 0.007, 8, 14, Math.PI]} /><StyledMaterial role="glass" /></mesh>
      </group>
    </group>
  );
}