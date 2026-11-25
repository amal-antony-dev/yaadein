// kit:env/balcony@1: a small home balcony: a railing, potted plants, a little round table with two chairs, rooftops
// and sky beyond. Open at the back, so a camera can circle the table.
// Origin: the middle of the balcony floor; the view is towards -z.
import { useMemo } from "react";
import { Anchor, GradientSky, StyledMaterial, rng, useSceneFog, type EnvProps } from "@yaadein/runtime";

type Params = { time?: "morning" | "day" | "dusk" | "night"; plants?: "jasmine" | "ferns" | "flowers" | "none" };

const SKY: Record<string, [string, string]> = {   // [horizon, top]
  morning: ["#ffe2b8", "#9ccfff"], day: ["#d6ecff", "#6fb4f2"], dusk: ["#ff9a6b", "#4b3b78"], night: ["#1e2a52", "#070b1d"],
};

export default function Balcony({ params, seed, quality }: EnvProps<Params>) {
  const time = params.time ?? "morning";
  const plants = params.plants ?? "flowers";
  const [horizon, top] = SKY[time];
  useSceneFog(horizon, 12, 45);
  const roofs = useMemo(() => {
    const r = rng(`${seed}:roofs`);
    return Array.from({ length: quality === "low" ? 18 : 34 }, () => ({
      x: (r() - 0.5) * 40, z: -8 - r() * 24, w: 2 + r() * 4, d: 2 + r() * 4, h: 2 + r() * 7, tint: r() }));
  }, [seed, quality]);

  return (
    <group>
      <GradientSky top={top} horizon={horizon} />

      {/* the balcony slab, a low wall at the sides, the railing at the front */}
      <mesh position={[0, -0.08, 0]}><boxGeometry args={[3.2, 0.16, 2.4]} /><StyledMaterial role="floor" /></mesh>
      {[-1.6, 1.6].map((x) => (
        <mesh key={x} position={[x, 0.5, 0]}><boxGeometry args={[0.1, 1.0, 2.4]} /><StyledMaterial role="wall" /></mesh>
      ))}
      <group position={[0, 0, -1.2]}>
        <mesh position={[0, 1.0, 0]}><boxGeometry args={[3.2, 0.06, 0.08]} /><StyledMaterial role="metal" /></mesh>
        {Array.from({ length: 17 }, (_, i) => (
          <mesh key={i} position={[-1.6 + i * 0.2, 0.5, 0]}><boxGeometry args={[0.03, 1.0, 0.03]} /><StyledMaterial role="metal" /></mesh>
        ))}
      </group>

      {/* rooftops below and beyond */}
      <group position={[0, -6, 0]}>
        {roofs.map((b, i) => (
          <mesh key={i} position={[b.x, b.h / 2, b.z]}>
            <boxGeometry args={[b.w, b.h, b.d]} />
            <StyledMaterial role={b.tint < 0.33 ? "wall" : b.tint < 0.66 ? "accent" : "floor"} />
          </mesh>
        ))}
      </group>

      {/* the little round table and two chairs */}
      <group position={[0, 0, -0.1]}>
        <mesh position={[0, 0.7, 0]}><cylinderGeometry args={[0.32, 0.32, 0.03, 20]} /><StyledMaterial role="wood" /></mesh>
        <mesh position={[0, 0.35, 0]}><cylinderGeometry args={[0.03, 0.05, 0.7, 8]} /><StyledMaterial role="metal" /></mesh>
        {[-1, 1].map((s) => (
          <group key={s} position={[s * 0.62, 0, 0.05]} rotation-y={s * Math.PI / 2}>
            <mesh position={[0, 0.45, 0]}><boxGeometry args={[0.42, 0.05, 0.42]} /><StyledMaterial role="wood" /></mesh>
            <mesh position={[0, 0.72, -0.19]}><boxGeometry args={[0.42, 0.5, 0.04]} /><StyledMaterial role="wood" /></mesh>
            {[[-0.18, -0.18], [0.18, -0.18], [-0.18, 0.18], [0.18, 0.18]].map(([x, z], k) => (
              <mesh key={k} position={[x, 0.22, z]}><boxGeometry args={[0.03, 0.44, 0.03]} /><StyledMaterial role="metal" /></mesh>
            ))}
          </group>
        ))}
      </group>

      {/* potted plants along the railing */}
      {plants !== "none" && [-1.3, -0.75, 0.8, 1.3].map((x) => <Plant key={x} x={x} kind={plants} />)}

      <Anchor name="entry" position={[0.4, 1.6, 2.7]} />
      <Anchor name="table" position={[0, 0.72, -0.1]} />
      <Anchor name="table.center" position={[0.05, 0.72, -0.1]} />
      <Anchor name="railing" position={[0, 1.25, -1.2]} />
      <Anchor name="view" position={[0, 1.5, -0.9]} />
    </group>
  );
}

function Plant({ x, kind }: { x: number; kind: "jasmine" | "ferns" | "flowers" }) {
  const bloom = kind === "jasmine" ? "#fffdf2" : kind === "flowers" ? "#ff7aa2" : null;
  return (
    <group position={[x, 0, -0.95]}>
      <mesh position={[0, 0.15, 0]}><cylinderGeometry args={[0.14, 0.11, 0.3, 10]} /><StyledMaterial role="accent" /></mesh>
      <mesh position={[0, 0.45, 0]}><icosahedronGeometry args={[0.26, 0]} /><StyledMaterial role="plant" /></mesh>
      {bloom && [[0.12, 0.6, 0.08], [-0.1, 0.55, 0.12], [0.05, 0.68, -0.08], [-0.14, 0.42, -0.05], [0.16, 0.44, -0.1]].map(([a, b, c], i) => (
        <mesh key={i} position={[a, b, c]}><sphereGeometry args={[0.035, 6, 4]} /><meshStandardMaterial color={bloom} emissive={bloom} emissiveIntensity={0.15} /></mesh>
      ))}
    </group>
  );
}
