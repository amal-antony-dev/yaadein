// kit:prop/oil_lamp@1: A tall multi-tiered brass oil lamp that flickers with soft warm flames and brightens when held.
// Built by an Author (author_attempts 123, judge 4/5), approved into the kit by the curator.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

const GLOW = { warm: "#ffc26b", cool: "#cfe4ff" } as const;
const DIM = 1.5, BRIGHT = 9.0;

export default function BrassMultiTierLamp({ params, animation, highlighted, quality }: PropProps<{ glow?: "warm" | "cool" }>) {
  const color = GLOW[params.glow ?? "warm"];
  const light = useRef<THREE.PointLight>(null);
  const flameGroup = useRef<THREE.Group>(null);
  const bulbMat = useRef<THREE.MeshBasicMaterial>(null);
  const haloMat = useRef<THREE.MeshBasicMaterial>(null);
  const started = useRef<{ name: string; key: number; t: number } | null>(null);

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;
    if (animation && started.current?.key !== animation.key) {
      started.current = { name: animation.name, key: animation.key, t: now };
    }
    const animName = started.current?.name;
    const animTime = started.current ? now - started.current.t : 0;
    
    const isBrightening = animName === "brighten_on_hold";
    const isFlickering = animName === "flicker";

    const t = isBrightening ? Math.min(1, animTime / 1.2) : 0;
    const k = t * t * (3 - 2 * t);

    let flickerVal = Math.sin(now * 18) * 0.3 + Math.cos(now * 27) * 0.2;
    if (isFlickering) {
      flickerVal *= (2.5 + Math.sin(animTime * 25) * 1.5);
    }

    const breathe = highlighted && !isBrightening ? 0.2 * Math.sin(now * 6) : 0;

    if (light.current) {
      const baseInt = isBrightening ? DIM + (BRIGHT - DIM) * k : DIM;
      light.current.intensity = Math.max(0.5, baseInt + flickerVal * 3.0 + breathe * 3);
    }

    if (flameGroup.current) {
      const scaleFlicker = 1 + flickerVal * 0.5 + (isBrightening ? k * 0.8 : 0) + breathe;
      flameGroup.current.scale.set(scaleFlicker, scaleFlicker * (1 + Math.sin(now * 30) * 0.3), scaleFlicker);
    }

    if (bulbMat.current) {
      const bInt = 0.8 + (isBrightening ? k * 1.5 : 0) + flickerVal * 0.4;
      bulbMat.current.color.set(color).multiplyScalar(Math.max(0.5, bInt));
    }

    if (haloMat.current) {
      haloMat.current.opacity = 0.25 + (isBrightening ? k * 0.4 : 0) + Math.abs(flickerVal) * 0.2;
    }
  });

  return (
    <group rotation-y={0.2}>
      <mesh position={[0, 0.01, 0]}><cylinderGeometry args={[0.12, 0.14, 0.02, 16]} /><StyledMaterial role="metal" /></mesh>
      <mesh position={[0, 0.12, 0]}><cylinderGeometry args={[0.02, 0.025, 0.2, 10]} /><StyledMaterial role="metal" /></mesh>
      
      <mesh position={[0, 0.22, 0]}><cylinderGeometry args={[0.09, 0.1, 0.03, 14]} /><StyledMaterial role="metal" /></mesh>
      <mesh position={[0, 0.3, 0]}><cylinderGeometry args={[0.015, 0.015, 0.12, 8]} /><StyledMaterial role="metal" /></mesh>
      
      <mesh position={[0, 0.36, 0]}><cylinderGeometry args={[0.06, 0.07, 0.025, 12]} /><StyledMaterial role="metal" /></mesh>
      
      <group ref={flameGroup} position={[0, 0.41, 0]}>
        <mesh>
          <sphereGeometry args={[0.035, 10, 8]} />
          <meshBasicMaterial ref={bulbMat} color={color} toneMapped={false} />
        </mesh>
        <mesh position={[0, 0.05, 0]}>
          <coneGeometry args={[0.025, 0.07, 8]} />
          <meshBasicMaterial color={color} toneMapped={false} />
        </mesh>
        <mesh position={[0, 0, 0]}>
          <sphereGeometry args={[0.15, 12, 8]} />
          <meshBasicMaterial ref={haloMat} color={color} transparent opacity={0.3} depthWrite={false} toneMapped={false} />
        </mesh>
        <pointLight ref={light} position={[0, 0.03, 0]} color={color} intensity={DIM} distance={quality === "low" ? 3 : 6} decay={1.5} />
      </group>
    </group>
  );
}