// kit:env/cliff_viewpoint@1: a grassy cliff edge high above the sea, a path leading to it, an open sky with the sun
// low on the horizon. Origin: the cliff top near the edge; the sea lies towards -z, far below.
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { Anchor, GradientSky, StyledMaterial, rng, useSceneFog, type EnvProps } from "@yaadein/runtime";

type Params = { time?: "sunset" | "dawn" | "day" | "night"; sea?: "calm" | "waves" };

const LOOK: Record<string, { top: string; horizon: string; sun: string; sea: string; sunY: number }> = {
  sunset: { top: "#3b2a5e", horizon: "#ff8a4c", sun: "#ffcf6b", sea: "#2c3f63", sunY: 6 },
  dawn:   { top: "#6c8fd6", horizon: "#ffc0a0", sun: "#fff0c0", sea: "#3c5f84", sunY: 8 },
  day:    { top: "#4f9be6", horizon: "#cfe8ff", sun: "#ffffff", sea: "#2f6f9e", sunY: 26 },
  night:  { top: "#050816", horizon: "#1a2448", sun: "#f4f1e0", sea: "#0b1428", sunY: 16 },
};

export default function CliffViewpoint({ params, seed, quality }: EnvProps<Params>) {
  const time = params.time ?? "sunset";
  const look = LOOK[time];
  useSceneFog(look.horizon, 40, 160);
  const grass = useMemo(() => {
    const r = rng(`${seed}:grass`);
    return Array.from({ length: quality === "low" ? 40 : 90 }, () => [(r() - 0.5) * 8, r() * 7.5 - 1.2, 0.08 + r() * 0.12] as const);
  }, [seed, quality]);

  return (
    <group>
      <GradientSky top={look.top} horizon={look.horizon} below={look.sea} />
      {/* the sun (or moon), just above the horizon as seen from the cliff edge, a little to the right */}
      <mesh position={[38, look.sunY, -120]}>
        <circleGeometry args={[time === "day" ? 3 : 5, 32]} />
        <meshBasicMaterial color={look.sun} fog={false} />
      </mesh>
      <mesh position={[38, look.sunY, -121]}>
        <circleGeometry args={[time === "day" ? 6 : 11, 32]} />
        <meshBasicMaterial color={look.sun} transparent opacity={0.25} fog={false} depthWrite={false} />
      </mesh>

      {/* the sea, far below, with the sun's path on the water */}
      <Sea color={look.sea} waves={params.sea === "waves"} quality={quality} />
      {time !== "day" && <SunGlints color={look.sun} seed={seed} />}


      {/* the cliff top: a grassy plateau that ends at the edge, with a rocky face falling to the sea */}
      <mesh position={[0, -0.25, 2.2]}><boxGeometry args={[10, 0.5, 8]} /><StyledMaterial role="plant" /></mesh>
      <mesh position={[0, -6.2, -1.6]}><boxGeometry args={[10, 12, 0.8]} /><StyledMaterial role="wood" /></mesh>
      {/* a sandy path to the edge */}
      <mesh rotation-x={-Math.PI / 2} position={[0, 0.005, 2.6]}><planeGeometry args={[0.9, 7]} /><StyledMaterial role="floor" /></mesh>
      {/* tufts of grass */}
      {grass.map(([x, z, h], i) => (
        <mesh key={i} position={[x, h / 2, z]}><coneGeometry args={[0.05, h, 4]} /><StyledMaterial role="plant" /></mesh>
      ))}
      {/* a rock near the edge */}
      <mesh position={[0.9, 0.15, -1.15]}><dodecahedronGeometry args={[0.32, 0]} /><StyledMaterial role="wall" /></mesh>

      <Anchor name="cliff_path" position={[0, 1.6, 6]} />
      {/* eye height at the edge, so a camera moving here looks out to sea, not down at the grass */}
      <Anchor name="cliff_edge" position={[0, 1.1, -1.4]} />
      {/* where a camera move to the edge ends: standing just back from it, eyes on the horizon */}
      <Anchor name="cliff_edge.view" position={[0, 1.55, 0.7]} />
      {/* low enough in the sky to be on screen from the edge */}
      <Anchor name="sky" position={[0, 2.6, -12]} />
      <Anchor name="edge_rock" position={[0.9, 0.42, -1.15]} />
    </group>
  );
}

function Sea({ color, waves, quality }: { color: string; waves: boolean; quality: string }) {
  const mesh = useRef<THREE.Mesh>(null);
  const segments = quality === "low" ? 24 : 48;
  useFrame(({ clock }) => {
    const geo = mesh.current?.geometry as THREE.PlaneGeometry | undefined;
    if (!geo) return;
    const p = geo.attributes.position, t = clock.elapsedTime, amp = waves ? 0.6 : 0.2;
    for (let i = 0; i < p.count; i++) p.setZ(i, Math.sin(p.getX(i) * 0.15 + t) * amp + Math.cos(p.getY(i) * 0.12 + t * 0.8) * amp);
    p.needsUpdate = true;
    geo.computeVertexNormals();
  });
  return (
    <mesh ref={mesh} rotation-x={-Math.PI / 2} position={[0, -12, -80]}>
      <planeGeometry args={[400, 160, segments, segments / 2]} />
      <meshStandardMaterial color={color} roughness={0.75} metalness={0} emissive={color} emissiveIntensity={0.45} flatShading />
    </mesh>
  );
}

/** the sun's path on the water: thin bright strips on a line from under the sun towards the viewer, shimmering */
function SunGlints({ color, seed }: { color: string; seed: string }) {
  const strips = useMemo(() => {
    const r = rng(`${seed}:glints`);
    return Array.from({ length: 26 }, () => {
      const z = -118 + r() * 70;                         // from the horizon towards the cliff
      const spread = 2 + (z + 118) * 0.06;               // wider as it comes closer
      return { x: 38 * (z / -120) + (r() - 0.5) * spread, z, w: 1.5 + r() * 4, phase: r() * 6.283 };
    });
  }, [seed]);
  const refs = useRef<(THREE.Mesh | null)[]>([]);
  useFrame(({ clock }) => strips.forEach((g, i) => {
    const m = refs.current[i];
    if (m) (m.material as THREE.MeshBasicMaterial).opacity = 0.25 + 0.35 * Math.max(0, Math.sin(clock.elapsedTime * 1.3 + g.phase));
  }));
  return (
    <group position={[0, -11.3, 0]}>
      {strips.map((g, i) => (
        <mesh key={i} ref={(m) => { refs.current[i] = m; }} rotation-x={-Math.PI / 2} position={[g.x, 0, g.z]}>
          <planeGeometry args={[g.w, 1.1]} />
          <meshBasicMaterial color={color} transparent opacity={0.4} fog={false} depthWrite={false} />
        </mesh>
      ))}
    </group>
  );
}
