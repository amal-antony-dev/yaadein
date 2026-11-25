// kit:prop/snack_packet@1: a small paper snack packet that tears open when tapped ("open").
// Code-built (no model file). Origin = the anchor it sits on; +y is up.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

const W = 0.13, H = 0.16, D = 0.04;   // within footprint [0.15, 0.1]

export default function SnackPacket({ params, animation, highlighted }: PropProps<{ label?: string }>) {
  const flap = useRef<THREE.Group>(null);
  const body = useRef<THREE.Group>(null);
  const opened = useRef<number | null>(null);   // time the "open" animation started
  const label = params.label ?? "snacks";

  useFrame(({ clock }) => {
    if (animation?.name === "open" && opened.current === null) opened.current = clock.elapsedTime;
    const t = opened.current === null ? 0 : Math.min(1, (clock.elapsedTime - opened.current) / 0.8);
    if (flap.current) flap.current.rotation.x = -t * 2.2;                          // top folds back
    if (body.current) body.current.position.y = Math.sin(clock.elapsedTime * 2) * (highlighted ? 0.008 : 0);
  });

  return (
    <group ref={body} rotation={[-0.35, 0.3, 0]} position={[0, D / 2 + 0.01, 0]}>
      {/* the packet lies tilted on the table */}
      <mesh position={[0, H / 2, 0]} castShadow>
        <boxGeometry args={[W, H, D]} />
        <StyledMaterial role="accent" emissive={highlighted ? 0.25 : 0.05} />
      </mesh>
      {/* a printed band; colour hints at the label */}
      <mesh position={[0, H * 0.45, D / 2 + 0.001]}>
        <planeGeometry args={[W * 0.86, H * 0.3]} />
        <StyledMaterial role={label === "murukku" ? "wood" : label === "sweets" ? "fabric" : "light"} />
      </mesh>
      {/* the top flap, hinged at the packet's top edge */}
      <group ref={flap} position={[0, H, 0]}>
        <mesh position={[0, 0.02, 0]}>
          <boxGeometry args={[W, 0.04, D * 0.9]} />
          <StyledMaterial role="accent" />
        </mesh>
      </group>
      {/* what's inside shows once it's open */}
      <mesh position={[0, H - 0.005, 0]}>
        <boxGeometry args={[W * 0.8, 0.012, D * 0.7]} />
        <StyledMaterial role="wood" />
      </mesh>
    </group>
  );
}
