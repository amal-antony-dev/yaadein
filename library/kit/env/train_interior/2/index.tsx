// kit:env/train_interior@2: inside a stylised train carriage. Facing seats with a small table by the window on the
// left, windows down both sides with scenery passing outside, overhead lamps, optional rain on the glass.
// Origin: floor centre; the carriage runs along z (forward = -z), aisle at x = 0.
// @2: the same carriage; "window.glass" is a point (for a line of text or rain on the glass), not a surface: a prop
// placed on the glass was never visible (found by the component render test).
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { Anchor, StyledMaterial, rng, useSceneFog, type EnvProps } from "@yaadein/runtime";

type Params = { time?: "night" | "dusk" | "dawn" | "morning" | "day"; rain_on_window?: boolean;
                window_view?: "passing_lights" | "fields" | "sea" };

const W = 2.8, L = 9, H = 2.4;                   // inner width, length, height
const SILL = 0.9, TOP = 1.75;                    // window opening between these heights
const BAYS = [-3, -1.2, 0.6, 2.4];               // seating bays along z (the table bay is -1.2)

const OUTSIDE: Record<string, { sky: string; ground: string; lamp: number }> = {
  night:   { sky: "#0b1026", ground: "#05070f", lamp: 1.6 },
  dusk:    { sky: "#5a3e6e", ground: "#1d1626", lamp: 1.1 },
  dawn:    { sky: "#f2b48c", ground: "#4a3a3a", lamp: 0.7 },
  morning: { sky: "#bfe0ff", ground: "#5d8c4e", lamp: 0.35 },
  day:     { sky: "#9fd0ff", ground: "#6b9a52", lamp: 0.25 },
};

export default function TrainInterior({ params, quality, seed }: EnvProps<Params>) {
  const time = params.time ?? "night";
  const view = params.window_view ?? "passing_lights";
  const out = OUTSIDE[time];
  useSceneFog(out.sky, 7, 16);

  return (
    <group>
      {/* floor, ceiling, end walls */}
      <mesh rotation-x={-Math.PI / 2} position={[0, 0, 0]}>
        <planeGeometry args={[W, L]} />
        <StyledMaterial role="floor" />
      </mesh>
      <mesh position={[0, 0.002, 0]} rotation-x={-Math.PI / 2}>
        <planeGeometry args={[0.7, L]} />
        <StyledMaterial role="fabric" />
      </mesh>
      <mesh rotation-x={Math.PI / 2} position={[0, H, 0]}>
        <planeGeometry args={[W, L]} />
        <StyledMaterial role="wall" />
      </mesh>
      {[-L / 2, L / 2].map((z) => (
        <mesh key={z} position={[0, H / 2, z]} rotation-y={z < 0 ? 0 : Math.PI}>
          <planeGeometry args={[W, H]} />
          <StyledMaterial role="wall" />
        </mesh>
      ))}

      {/* side walls with window openings: lower panel, upper panel, pillars between windows */}
      {[-1, 1].map((side) => (
        <group key={side} position={[side * W / 2, 0, 0]} rotation-y={-side * Math.PI / 2}>
          <mesh position={[0, SILL / 2, 0]}><planeGeometry args={[L, SILL]} /><StyledMaterial role="wall" /></mesh>
          <mesh position={[0, (TOP + H) / 2, 0]}><planeGeometry args={[L, H - TOP]} /><StyledMaterial role="wall" /></mesh>
          {[-4.2, -2.1, 0, 2.1, 4.2].map((x) => (
            <mesh key={x} position={[x, (SILL + TOP) / 2, 0.01]}>
              <boxGeometry args={[0.35, TOP - SILL, 0.06]} /><StyledMaterial role="wall" />
            </mesh>
          ))}
          <mesh position={[0, (SILL + TOP) / 2, -0.02]}>
            <planeGeometry args={[L, TOP - SILL]} /><StyledMaterial role="glass" />
          </mesh>
        </group>
      ))}

      {/* the world outside, scrolling past on both sides */}
      <Outside side={-1} view={view} out={out} quality={quality} seed={seed} />
      <Outside side={1} view={view} out={out} quality={quality} seed={`${seed}:r`} />
      {params.rain_on_window && <Rain quality={quality} seed={seed} />}

      {/* seats: facing pairs on both sides; a table by the left window in the -1.2 bay */}
      {BAYS.map((z) => [-1, 1].map((side) => (
        <group key={`${z}:${side}`}>
          <Seat position={[side * 0.95, 0, z - 0.55]} facing={1} />
          <Seat position={[side * 0.95, 0, z + 0.55]} facing={-1} />
        </group>
      )))}
      <group position={[-1.05, 0, -1.2]}>
        <mesh position={[0, 0.72, 0]}><boxGeometry args={[0.55, 0.04, 0.42]} /><StyledMaterial role="wood" /></mesh>
        <mesh position={[0.2, 0.36, 0]}><cylinderGeometry args={[0.025, 0.025, 0.72, 8]} /><StyledMaterial role="metal" /></mesh>
      </group>

      {/* overhead lamps (emissive panels; two real lights keep it cheap) */}
      {BAYS.map((z) => (
        <mesh key={z} position={[0, H - 0.03, z]}>
          <boxGeometry args={[0.5, 0.03, 0.9]} /><StyledMaterial role="light" emissive={out.lamp} />
        </mesh>
      ))}
      <pointLight position={[0, H - 0.3, -1.2]} intensity={out.lamp * 2.2} distance={5} color="#ffd9a0" />
      <pointLight position={[0, H - 0.3, 2.4]} intensity={out.lamp * 1.6} distance={5} color="#ffd9a0" />

      <Anchor name="aisle" position={[0, 1.6, 3.4]} />
      <Anchor name="seat_left" position={[-0.85, 0.85, -1.2]} />
      <Anchor name="seat_left.table" position={[-1.05, 0.74, -1.2]} />
      <Anchor name="window.glass" position={[-1.37, 1.38, -1.2]} />
      <Anchor name="window.view" position={[-0.9, 1.35, -0.6]} />
      {/* framing: where the camera stands when it moves to the seat (beside the table, in the aisle) */}
      <Anchor name="seat_left.view" position={[0.45, 1.42, -0.55]} />
    </group>
  );
}

function Seat({ position, facing }: { position: [number, number, number]; facing: 1 | -1 }) {
  return (
    <group position={position} rotation-y={facing === 1 ? 0 : Math.PI}>
      <mesh position={[0, 0.42, 0]}><boxGeometry args={[0.8, 0.12, 0.48]} /><StyledMaterial role="fabric" /></mesh>
      <mesh position={[0, 0.78, -0.22]}><boxGeometry args={[0.8, 0.62, 0.1]} /><StyledMaterial role="fabric" /></mesh>
      <mesh position={[0, 0.18, 0]}><boxGeometry args={[0.7, 0.36, 0.4]} /><StyledMaterial role="metal" /></mesh>
    </group>
  );
}

/** Scenery moving past one side: lights at night, trees on fields, a horizon line at sea. */
function Outside({ side, view, out, quality, seed }: { side: number; view: string; out: typeof OUTSIDE[string];
                                                      quality: string; seed: string }) {
  const group = useRef<THREE.Group>(null);
  const count = quality === "low" ? 14 : 28;
  const items = useMemo(() => {
    const r = rng(seed);
    return Array.from({ length: count }, (_, i) => ({ z: -18 + (i / count) * 36, x: 2 + r() * 6, h: 0.3 + r() * 1.2,
                                                       y: 0.5 + r() * 1.8, s: 0.5 + r() }));
  }, [seed, count]);
  useFrame((_, dt) => {
    if (!group.current) return;
    group.current.children.forEach((c) => {
      c.position.z += dt * 6 * c.userData.s;
      if (c.position.z > 18) c.position.z -= 36;
    });
  });
  return (
    <group position={[side * (W / 2), 0, 0]}>
      <mesh position={[side * 10, 4, 0]} rotation-y={-side * Math.PI / 2}>
        <planeGeometry args={[60, 14]} /><meshBasicMaterial color={out.sky} fog={false} />
      </mesh>
      <mesh position={[side * 9, -0.6, 0]} rotation-x={-Math.PI / 2}>
        <planeGeometry args={[18, 60]} /><meshBasicMaterial color={view === "sea" ? "#1f4d6b" : out.ground} />
      </mesh>
      <group ref={group}>
        {items.map((it, i) => (
          <mesh key={i} position={[side * it.x, view === "passing_lights" ? it.y : it.h / 2 - 0.5, it.z]} userData={{ s: it.s }}>
            {view === "passing_lights"
              ? <><sphereGeometry args={[0.05, 6, 4]} /><meshBasicMaterial color={i % 3 ? "#ffd27a" : "#9ad1ff"} fog={false} /></>
              : view === "fields"
                ? <><coneGeometry args={[0.35, it.h + 0.6, 6]} /><meshStandardMaterial color="#3f6b3a" flatShading /></>
                : <><boxGeometry args={[0.05, 0.05, 0.05]} /><meshBasicMaterial color="#ffffff" /></>}
          </mesh>
        ))}
      </group>
    </group>
  );
}

/** Rain streaks sliding down the window glass. */
function Rain({ quality, seed }: { quality: string; seed: string }) {
  const count = quality === "low" ? 40 : 90;
  const ref = useRef<THREE.InstancedMesh>(null);
  const drops = useMemo(() => {
    const r = rng(`${seed}:rain`);
    return Array.from({ length: count }, () => ({ z: -4.4 + r() * 8.8, y: SILL + r() * (TOP - SILL), v: 0.3 + r() * 0.5,
                                                  side: r() < 0.5 ? -1 : 1 }));
  }, [seed, count]);
  const m = useMemo(() => new THREE.Matrix4(), []);
  useFrame((_, dt) => {
    if (!ref.current) return;
    drops.forEach((d, i) => {
      d.y -= dt * d.v;
      if (d.y < SILL) d.y = TOP;
      m.makeTranslation(d.side * (W / 2 - 0.03), d.y, d.z);
      ref.current!.setMatrixAt(i, m);
    });
    ref.current.instanceMatrix.needsUpdate = true;
  });
  return (
    <instancedMesh ref={ref} args={[undefined, undefined, count]}>
      <boxGeometry args={[0.008, 0.08, 0.008]} />
      <meshBasicMaterial color="#cfe6ff" transparent opacity={0.6} />
    </instancedMesh>
  );
}
