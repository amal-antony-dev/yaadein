// kit:prop/glowing_sun@1: A compact low-poly golden-yellow sun that brilliantly pulses and flares when tapped.
// Built by an Author (author_attempts 75, judge 4/5), approved into the kit by the curator.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

export default function LowPolySun({ params, animation, highlighted, quality }: PropProps<{ glow_intensity?: string; pulse_speed?: string }>) {
  const sunRef = useRef<THREE.Group>(null);
  const lightRef = useRef<THREE.PointLight>(null);
  const haloRef = useRef<THREE.Mesh>(null);
  const coreRef = useRef<THREE.Mesh>(null);
  const animState = useRef<{ name: string; key: number; time: number } | null>(null);

  const intensityMult = params.glow_intensity === "intense" ? 1.8 : params.glow_intensity === "soft" ? 1.0 : 1.4;
  const speedMult = params.pulse_speed === "fast" ? 2.5 : params.pulse_speed === "medium" ? 1.7 : 1.0;

  useFrame(({ clock }) => {
    const t = clock.elapsedTime;
    if (animation && animState.current?.key !== animation.key) {
      animState.current = { name: animation.name, key: animation.key, time: t };
    }

    const elapsed = animState.current ? t - animState.current.time : 0;
    const isFlare = animState.current?.name === "flare" && elapsed < 2.5;
    const isPulse = animState.current?.name === "pulse" && elapsed < 3.5;

    let scaleFactor = 1.1;
    let lightIntensity = 4.0 * intensityMult;

    if (isFlare) {
      const p = elapsed / 2.5;
      const surge = Math.sin(p * Math.PI);
      scaleFactor += surge * 0.9;
      lightIntensity += surge * 8.0;
    } else if (isPulse || (!animState.current && highlighted)) {
      const pulseWave = Math.abs(Math.sin(t * 5 * speedMult));
      scaleFactor += pulseWave * 0.3;
      lightIntensity += pulseWave * 4.0;
    } else {
      scaleFactor += Math.sin(t * 1.5) * 0.05;
    }

    if (sunRef.current) {
      sunRef.current.scale.setScalar(scaleFactor);
      sunRef.current.rotation.y = t * 0.4;
      sunRef.current.rotation.x = Math.sin(t * 0.2) * 0.2;
    }

    if (lightRef.current) {
      lightRef.current.intensity = Math.max(2.0, lightIntensity);
    }

    if (haloRef.current) {
      const mat = haloRef.current.material as THREE.MeshBasicMaterial;
      if (mat) {
        mat.opacity = 0.4 + (isFlare ? 0.5 : 0.0) + (isPulse ? 0.4 : 0.0);
      }
    }
  });

  return (
    <group position={[0, 0.25, 0]}>
      <group ref={sunRef}>
        <mesh ref={coreRef}>
          <icosahedronGeometry args={[0.12, 1]} />
          <StyledMaterial role="accent" />
        </mesh>
        <mesh ref={haloRef}>
          <sphereGeometry args={[0.22, 12, 12]} />
          <meshBasicMaterial color="#ffee88" transparent opacity={0.4} depthWrite={false} toneMapped={false} />
        </mesh>
      </group>
      <pointLight ref={lightRef} position={[0, 0, 0]} color="#ffee88" distance={quality === "low" ? 3 : 6} decay={1.2} />
    </group>
  );
}