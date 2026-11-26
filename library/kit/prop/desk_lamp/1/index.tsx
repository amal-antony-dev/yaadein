// kit:prop/desk_lamp@1: a small desk lamp with a warm (or cool) glow. "brighten" turns the light up over ~1.5 s and
// keeps it bright: the bulb, the inside of the shade and a real point light that lights the surroundings.
// Code-built (no model file). Origin = the anchor it stands on; +y is up. Footprint 0.2 x 0.2.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

const GLOW = { warm: "#ffc26b", cool: "#cfe4ff" } as const;
const DIM = 0.9, BRIGHT = 7;   // point light intensity before and after "brighten"

export default function DeskLamp({ params, animation, highlighted, quality }: PropProps<{ glow?: "warm" | "cool" }>) {
  const color = GLOW[params.glow ?? "warm"];
  const light = useRef<THREE.PointLight>(null);
  const bulb = useRef<THREE.MeshBasicMaterial>(null);
  const halo = useRef<THREE.Mesh>(null);
  const started = useRef<{ key: number; t: number } | null>(null);

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;
    if (animation?.name === "brighten" && started.current?.key !== animation.key) started.current = { key: animation.key, t: now };
    const t = started.current ? Math.min(1, (now - started.current.t) / 1.5) : 0;
    const k = t * t * (3 - 2 * t);                                            // smoothstep
    const breathe = highlighted && !started.current ? 0.12 * Math.sin(now * 3) : 0;
    if (light.current) light.current.intensity = DIM + (BRIGHT - DIM) * k + breathe * 2;
    if (bulb.current) bulb.current.color.set(color).multiplyScalar(0.75 + 0.6 * k + breathe);
    if (halo.current) {
      halo.current.scale.setScalar(0.6 + 0.9 * k);
      (halo.current.material as THREE.MeshBasicMaterial).opacity = 0.12 + 0.28 * k;
    }
  });

  return (
    <group rotation-y={-0.6}>
      {/* base and stem */}
      <mesh position={[0, 0.012, 0]}><cylinderGeometry args={[0.07, 0.08, 0.024, 16]} /><StyledMaterial role="metal" /></mesh>
      <mesh position={[0, 0.15, 0]}><cylinderGeometry args={[0.008, 0.008, 0.26, 8]} /><StyledMaterial role="metal" /></mesh>
      {/* the head, tilted down and forward */}
      <group position={[0, 0.28, 0]} rotation-x={0.5}>
        <mesh position={[0, 0, 0.03]} rotation-x={Math.PI / 2}><cylinderGeometry args={[0.008, 0.008, 0.07, 8]} /><StyledMaterial role="metal" /></mesh>
        <group position={[0, -0.01, 0.07]} rotation-x={-0.4}>
          <mesh><coneGeometry args={[0.07, 0.09, 18, 1, true]} /><StyledMaterial role="accent" /></mesh>
          <mesh position={[0, -0.025, 0]}>
            <sphereGeometry args={[0.022, 12, 8]} />
            <meshBasicMaterial ref={bulb} color={color} toneMapped={false} />
          </mesh>
          <mesh ref={halo} position={[0, -0.04, 0]}>
            <sphereGeometry args={[0.1, 16, 12]} />
            <meshBasicMaterial color={color} transparent opacity={0.12} depthWrite={false} toneMapped={false} />
          </mesh>
          <pointLight ref={light} position={[0, -0.06, 0]} color={color} intensity={DIM} distance={quality === "low" ? 3 : 5}
                      decay={1.6} />
        </group>
      </group>
    </group>
  );
}
