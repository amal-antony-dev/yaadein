// kit:prop/lantern@1: A small traditional brass lantern with a warm golden flame that can rise upward and pulse its glow.
// Built by an Author (author_attempts 77, judge 4/5), approved into the kit by the curator.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

export default function GoldenLantern({ params, animation, highlighted, quality }: PropProps<{ glow_intensity?: "soft" | "bright"; lift_height?: "low" | "high" }>) {
  const lanternGroup = useRef<THREE.Group>(null);
  const lightRef = useRef<THREE.PointLight>(null);
  const flameRef = useRef<THREE.Mesh>(null);
  const started = useRef<{ name: string; key: number; t: number } | null>(null);

  const isBright = params.glow_intensity === "bright";
  const liftMax = params.lift_height === "high" ? 0.35 : 0.18;

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;
    if (animation && (!started.current || started.current.key !== animation.key || started.current.name !== animation.name)) {
      started.current = { name: animation.name, key: animation.key, t: now };
    }

    let currentY = 0;
    let pulseScale = 1;

    if (started.current) {
      const elapsed = now - started.current.t;
      if (started.current.name === "rise") {
        const t = Math.min(1, elapsed / 1.2);
        const k = t * t * (3 - 2 * t);
        currentY = k * liftMax;
      } else if (started.current.name === "glow_pulse") {
        const t = Math.sin(elapsed * 6);
        pulseScale = 1 + t * 0.25;
      }
    }

    const breathe = highlighted && !started.current ? 0.1 * Math.sin(now * 4) : 0;

    if (lanternGroup.current) {
      lanternGroup.current.position.y = currentY;
    }

    const baseIntensity = isBright ? 3.5 : 2.0;

    if (lightRef.current) {
      lightRef.current.intensity = (baseIntensity * pulseScale + breathe * 1.5) * Math.max(0.3, 1 - currentY * 0.8);
      lightRef.current.position.y = 0.09 + currentY;
    }

    if (flameRef.current) {
      flameRef.current.scale.set(0.8 + breathe * 0.5, (1 + breathe) * pulseScale, 0.8 + breathe * 0.5);
    }
  });

  return (
    <group ref={lanternGroup}>
      {/* Base stand */}
      <mesh position={[0, 0.01, 0]}>
        <cylinderGeometry args={[0.08, 0.09, 0.02, 12]} />
        <StyledMaterial role="accent" />
      </mesh>
      {/* Bottom plate */}
      <mesh position={[0, 0.025, 0]}>
        <cylinderGeometry args={[0.07, 0.07, 0.01, 12]} />
        <StyledMaterial role="accent" />
      </mesh>
      {/* Corner posts */}
      {[-0.04, 0.04].map((x, xi) =>
        [-0.04, 0.04].map((z, zi) => (
          <mesh key={`post-${xi}-${zi}`} position={[x, 0.09, z]}>
            <cylinderGeometry args={[0.005, 0.005, 0.12, 6]} />
            <StyledMaterial role="accent" />
          </mesh>
        ))
      )}
      {/* Glass enclosure */}
      <mesh position={[0, 0.09, 0]}>
        <cylinderGeometry args={[0.055, 0.055, 0.11, 12, 1, true]} />
        <StyledMaterial role="glass" />
      </mesh>
      {/* Top cap / roof */}
      <mesh position={[0, 0.16, 0]}>
        <coneGeometry args={[0.075, 0.06, 12]} />
        <StyledMaterial role="accent" />
      </mesh>
      {/* Top ring handle */}
      <mesh position={[0, 0.20, 0]} rotation={[Math.PI / 2, 0, 0]}>
        <torusGeometry args={[0.02, 0.006, 8, 16]} />
        <StyledMaterial role="accent" />
      </mesh>
      {/* Flame inside */}
      <mesh ref={flameRef} position={[0, 0.09, 0]}>
        <sphereGeometry args={[0.02, 8, 8]} />
        <meshBasicMaterial color="#ffb732" toneMapped={false} />
      </mesh>
      {/* Point light tracking the lantern height exactly */}
      <pointLight
        ref={lightRef}
        position={[0, 0.09, 0]}
        color="#ffae19"
        intensity={isBright ? 3.5 : 2.0}
        distance={quality === "low" ? 2.5 : 4}
        decay={1.8}
      />
    </group>
  );
}
