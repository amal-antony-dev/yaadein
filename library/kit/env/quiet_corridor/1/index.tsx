// kit:env/quiet_corridor@1: a calm, softly lit corridor (a hospital, school or office hallway). Doors along both
// walls, ceiling light panels, a bench with a small side table, a window at the far end showing the sky.
// Origin: floor centre; the corridor runs along z (forward = -z).
import { Anchor, StyledMaterial, useSceneFog, type EnvProps } from "@yaadein/runtime";

type Params = { time?: "night" | "dusk" | "dawn" | "morning" | "day"; mood?: "calm" | "hopeful" };

const W = 2.6, L = 12, H = 2.8;
const SKY: Record<string, string> = { night: "#101a3a", dusk: "#6a4a7a", dawn: "#f0b08a", morning: "#c8e4ff", day: "#a8d4ff" };

export default function QuietCorridor({ params }: EnvProps<Params>) {
  const time = params.time ?? "night";
  const hopeful = params.mood === "hopeful";
  const lightColor = hopeful ? "#fff1d6" : "#e6efff";
  const lamp = time === "night" || time === "dusk" ? 0.9 : 0.45;
  useSceneFog(hopeful ? "#2a2433" : "#1a2030", 6, 15);

  return (
    <group>
      <mesh rotation-x={-Math.PI / 2}><planeGeometry args={[W, L]} /><StyledMaterial role="floor" /></mesh>
      {/* a runner of lighter tiles down the middle */}
      {Array.from({ length: 12 }, (_, i) => (
        <mesh key={i} rotation-x={-Math.PI / 2} position={[0, 0.002, -L / 2 + 0.5 + i]}>
          <planeGeometry args={[0.9, 0.9]} /><StyledMaterial role="wall" />
        </mesh>
      ))}
      <mesh rotation-x={Math.PI / 2} position={[0, H, 0]}><planeGeometry args={[W, L]} /><StyledMaterial role="wall" /></mesh>
      {[-1, 1].map((side) => (
        <mesh key={side} position={[side * W / 2, H / 2, 0]} rotation-y={-side * Math.PI / 2}>
          <planeGeometry args={[L, H]} /><StyledMaterial role="wall" />
        </mesh>
      ))}
      {/* a skirting line and a handrail along both walls */}
      {[-1, 1].map((side) => (
        <group key={side}>
          <mesh position={[side * (W / 2 - 0.02), 0.06, 0]}><boxGeometry args={[0.04, 0.12, L]} /><StyledMaterial role="wood" /></mesh>
          <mesh position={[side * (W / 2 - 0.06), 0.9, 0]}><boxGeometry args={[0.05, 0.05, L]} /><StyledMaterial role="metal" /></mesh>
        </group>
      ))}
      {/* doors */}
      {[[-1, 1.5], [1, 0.5], [-1, -2.5], [1, -4.5]].map(([side, z]) => (
        <group key={`${side}:${z}`} position={[side * (W / 2 - 0.01), 0, z]} rotation-y={-side * Math.PI / 2}>
          <mesh position={[0, 1.05, 0]}><planeGeometry args={[1.0, 2.1]} /><StyledMaterial role="accent" /></mesh>
          <mesh position={[0.32, 1.0, 0.02]}><boxGeometry args={[0.06, 0.06, 0.04]} /><StyledMaterial role="metal" /></mesh>
        </group>
      ))}
      {/* the end wall with a window to the sky */}
      <group position={[0, 0, -L / 2]}>
        <mesh position={[0, H / 2, 0]}><planeGeometry args={[W, H]} /><StyledMaterial role="wall" /></mesh>
        <mesh position={[0, 1.55, 0.01]}><planeGeometry args={[1.2, 1.0]} /><meshBasicMaterial color={SKY[time]} fog={false} /></mesh>
        {time === "night" && <mesh position={[0.3, 1.8, 0.02]}><circleGeometry args={[0.09, 16]} /><meshBasicMaterial color="#fff6d8" fog={false} /></mesh>}
        <mesh position={[0, 1.55, 0.03]}><boxGeometry args={[1.28, 0.05, 0.04]} /><StyledMaterial role="wood" /></mesh>
        <mesh position={[0, 1.55, 0.03]}><boxGeometry args={[0.05, 1.08, 0.04]} /><StyledMaterial role="wood" /></mesh>
      </group>
      {/* ceiling light panels and two real lights */}
      {[3, 0, -3].map((z) => (
        <mesh key={z} position={[0, H - 0.02, z]}><boxGeometry args={[0.7, 0.03, 1.2]} /><StyledMaterial role="light" emissive={lamp} /></mesh>
      ))}
      <pointLight position={[0, H - 0.4, 0]} intensity={2.4 * lamp} distance={6} color={lightColor} />
      <pointLight position={[0, H - 0.4, -3]} intensity={2.4 * lamp} distance={6} color={lightColor} />

      {/* the bench on the right, with a small side table at its far end */}
      <group position={[W / 2 - 0.35, 0, -2.5]}>
        <mesh position={[0, 0.45, 0]}><boxGeometry args={[0.45, 0.08, 1.4]} /><StyledMaterial role="wood" /></mesh>
        <mesh position={[0.18, 0.75, 0]}><boxGeometry args={[0.06, 0.55, 1.4]} /><StyledMaterial role="wood" /></mesh>
        {[-0.6, 0.6].map((z) => (
          <mesh key={z} position={[0, 0.22, z]}><boxGeometry args={[0.4, 0.44, 0.06]} /><StyledMaterial role="metal" /></mesh>
        ))}
        <group position={[-0.02, 0, -0.95]}>
          <mesh position={[0, 0.58, 0]}><boxGeometry args={[0.42, 0.04, 0.42]} /><StyledMaterial role="wood" /></mesh>
          <mesh position={[0, 0.28, 0]}><boxGeometry args={[0.34, 0.56, 0.34]} /><StyledMaterial role="wall" /></mesh>
        </group>
      </group>

      <Anchor name="corridor_start" position={[0, 1.6, 4.6]} />
      <Anchor name="bench" position={[W / 2 - 0.35, 0.6, -2.5]} />
      <Anchor name="bench.end" position={[W / 2 - 0.37, 0.6, -3.45]} />
      <Anchor name="bench.view" position={[-0.45, 1.35, -0.6]} />
      <Anchor name="window" position={[0, 1.55, -L / 2 + 0.05]} />
    </group>
  );
}
