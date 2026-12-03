// kit:prop/snack_packet@2: A small detailed paper snack packet that can be tapped open and emits a cozy glow pulse.
// Built by an Author (author_attempts 44, judge 4/5), approved into the kit by the curator.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

const W = 0.13,
  H = 0.16,
  D = 0.04;

export default function GlowingSnackPacket({
  params,
  animation,
  highlighted,
}: PropProps<{ label?: string; glow?: "warm" | "cool" }>) {
  const flap = useRef<THREE.Group>(null);
  const body = useRef<THREE.Group>(null);
  const packetMesh = useRef<THREE.Mesh>(null);
  const pointLightRef = useRef<THREE.PointLight>(null);
  const haloRef = useRef<THREE.Mesh>(null);

  const opened = useRef<number | null>(null);
  const pulseStart = useRef<{ key: number; time: number } | null>(null);
  const label = params.label ?? "snacks";
  const glowColorHex = params.glow === "cool" ? "#cfe4ff" : "#ffb347";

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;

    if (animation?.name === "open" && opened.current === null) {
      opened.current = now;
    }
    const tOpen = opened.current === null ? 0 : Math.min(1, (now - opened.current) / 0.5);
    if (flap.current) {
      flap.current.rotation.x = -tOpen * 2.8;
    }

    if (animation?.name === "glow_pulse") {
      if (!pulseStart.current || pulseStart.current.key !== animation.key) {
        pulseStart.current = { key: animation.key, time: now };
      }
    }

    const pulseElapsed = pulseStart.current ? now - pulseStart.current.time : 0;
    const activePulse = pulseStart.current && pulseElapsed < 2.5 ? Math.sin((pulseElapsed / 2.5) * Math.PI) * 3.0 : 0;
    const highlightPulse = highlighted ? Math.sin(now * 5) * 0.3 + 0.3 : 0;
    const totalIntensity = Math.max(activePulse, highlightPulse) * 6.0 + 0.4;

    if (body.current) {
      body.current.position.y = (D / 2 + 0.01) + Math.sin(now * 6) * (highlighted ? 0.015 : 0);
    }

    if (packetMesh.current) {
      const mat = packetMesh.current.material as any;
      mat.emissive.set(glowColorHex);
      mat.emissiveIntensity = totalIntensity * 0.8;
    }

    if (pointLightRef.current) {
      pointLightRef.current.intensity = totalIntensity * 4;
    }

    if (haloRef.current) {
      const scale = 0.3 + (totalIntensity * 0.15);
      haloRef.current.scale.setScalar(scale);
      (haloRef.current.material as THREE.MeshBasicMaterial).opacity = Math.min(0.8, 0.2 + totalIntensity * 0.15);
    }
  });

  return (
    <group ref={body} rotation={[-0.35, 0.3, 0]} position={[0, D / 2 + 0.01, 0]}>
      {/* Main crinkled packet body using cylinder/box combo for shape */}
      <mesh ref={packetMesh} position={[0, H / 2, 0]} castShadow>
        <boxGeometry args={[W, H, D]} />
        <StyledMaterial role="accent" />
      </mesh>

      {/* Top crimped seal edge */}
      <mesh position={[0, H - 0.005, 0]}>
        <boxGeometry args={[W * 0.98, 0.01, D * 0.98]} />
        <StyledMaterial role="metal" />
      </mesh>

      {/* Bottom crimped seal edge */}
      <mesh position={[0, 0.005, 0]}>
        <boxGeometry args={[W * 0.98, 0.01, D * 0.98]} />
        <StyledMaterial role="metal" />
      </mesh>

      {/* Center label band */}
      <group position={[0, H * 0.45, D / 2 + 0.001]}>
        <mesh>
          <planeGeometry args={[W * 0.85, H * 0.32]} />
          <StyledMaterial role={label === "murukku" ? "wood" : label === "sweets" ? "fabric" : "light"} />
        </mesh>
      </group>

      {/* Folded / Tear-away top flap */}
      <group ref={flap} position={[0, H, 0]}>
        <mesh position={[0, 0.015, 0]}>
          <boxGeometry args={[W, 0.03, D * 0.9]} />
          <StyledMaterial role="accent" />
        </mesh>
      </group>

      {/* Contents revealed inside */}
      <mesh position={[0, H - 0.02, 0]}>
        <boxGeometry args={[W * 0.75, 0.02, D * 0.6]} />
        <StyledMaterial role="wood" />
      </mesh>

      {/* Contained soft inner glow halo */}
      <mesh ref={haloRef} position={[0, H * 0.5, 0]}>
        <sphereGeometry args={[0.04, 12, 12]} />
        <meshBasicMaterial color={glowColorHex} transparent opacity={0.3} depthWrite={false} toneMapped={false} />
      </mesh>

      {/* Point light for soft illumination */}
      <pointLight
        ref={pointLightRef}
        position={[0, H * 0.5, 0]}
        color={glowColorHex}
        intensity={1}
        distance={2.0}
        decay={2}
      />
    </group>
  );
}