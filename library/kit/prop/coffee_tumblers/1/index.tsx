// kit:prop/coffee_tumblers@1: two South Indian filter-coffee sets (a steel tumbler standing in its dabarah), with
// optional steam. "clink" lifts both tumblers, tips them together until they touch, and sets them back down.
// Code-built (no model file). Origin = the anchor (a table top); +y is up. Footprint 0.25 x 0.15.
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, rng, type PropProps } from "@yaadein/runtime";

const SETS = [-0.065, 0.065];
const CLINK_S = 1.4;

export default function CoffeeTumblers({ params, animation, highlighted, quality, seed }: PropProps<{ steam?: boolean }>) {
  const steam = params.steam ?? true;
  const tumblers = useRef<(THREE.Group | null)[]>([]);
  const started = useRef<{ key: number; t: number } | null>(null);

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;
    if (animation?.name === "clink" && started.current?.key !== animation.key) started.current = { key: animation.key, t: now };
    const t = started.current ? Math.min(1, (now - started.current.t) / CLINK_S) : 1;
    // up and together (0..0.45), a small tap at the touch (0.45..0.55), back down (0.55..1)
    const lift = t < 0.45 ? ease(t / 0.45) : t < 0.55 ? 1 : 1 - ease((t - 0.55) / 0.45);
    const tap = t > 0.45 && t < 0.55 ? Math.sin(((t - 0.45) / 0.1) * Math.PI) * 0.01 : 0;
    const idle = highlighted && !started.current ? Math.sin(now * 3) * 0.004 : 0;
    tumblers.current.forEach((g, i) => {
      if (!g) return;
      const side = i === 0 ? 1 : -1;                 // towards the other one
      g.position.set(SETS[i] + side * (lift * 0.03 + tap), lift * 0.09 + idle, 0);
      g.rotation.z = -side * lift * 0.35;
    });
  });

  return (
    <group>
      {SETS.map((x, i) => (
        <group key={i}>
          <Dabarah x={x} />
          <group ref={(g) => { tumblers.current[i] = g; }} position={[x, 0, 0]}>
            <Tumbler />
            {steam && <Steam seed={`${seed}:${i}`} count={quality === "low" ? 3 : 5} />}
          </group>
        </group>
      ))}
    </group>
  );
}

const ease = (t: number) => t * t * (3 - 2 * t);

/** the wide, low bowl the tumbler stands in */
function Dabarah({ x }: { x: number }) {
  return (
    <group position={[x, 0, 0]}>
      <mesh position={[0, 0.006, 0]}><cylinderGeometry args={[0.035, 0.032, 0.012, 20]} /><StyledMaterial role="metal" /></mesh>
      <mesh position={[0, 0.022, 0]}><cylinderGeometry args={[0.058, 0.038, 0.024, 20, 1, true]} /><StyledMaterial role="metal" /></mesh>
      <mesh position={[0, 0.034, 0]} rotation-x={Math.PI / 2}><torusGeometry args={[0.058, 0.003, 6, 24]} /><StyledMaterial role="metal" /></mesh>
    </group>
  );
}

/** the tall tumbler, with coffee at the top; it stands inside the dabarah */
function Tumbler() {
  return (
    <group position={[0, 0.012, 0]}>
      <mesh position={[0, 0.045, 0]}><cylinderGeometry args={[0.032, 0.026, 0.09, 20, 1, true]} /><StyledMaterial role="metal" /></mesh>
      <mesh position={[0, 0.001, 0]}><cylinderGeometry args={[0.026, 0.026, 0.002, 20]} /><StyledMaterial role="metal" /></mesh>
      <mesh position={[0, 0.09, 0]} rotation-x={Math.PI / 2}><torusGeometry args={[0.032, 0.0025, 6, 24]} /><StyledMaterial role="metal" /></mesh>
      <mesh position={[0, 0.08, 0]} rotation-x={-Math.PI / 2}>
        <circleGeometry args={[0.03, 20]} />
        <meshStandardMaterial color="#c08a5a" roughness={0.6} />
      </mesh>
    </group>
  );
}

/** soft puffs rising from the cup, each on its own loop */
function Steam({ seed, count }: { seed: string; count: number }) {
  const puffs = useMemo(() => {
    const r = rng(seed);
    return Array.from({ length: count }, () => ({ phase: r(), dx: (r() - 0.5) * 0.02, speed: 0.25 + r() * 0.15, size: 0.018 + r() * 0.012 }));
  }, [seed, count]);
  const refs = useRef<(THREE.Sprite | null)[]>([]);
  useFrame(({ clock }) => {
    puffs.forEach((p, i) => {
      const m = refs.current[i];
      if (!m) return;
      const u = (clock.elapsedTime * p.speed + p.phase) % 1;              // 0 = at the cup, 1 = gone
      m.position.set(p.dx + Math.sin((u + p.phase) * 6) * 0.01, 0.1 + u * 0.16, 0);
      m.scale.setScalar(p.size * (1 + u * 2.2));
      (m.material as THREE.SpriteMaterial).opacity = 0.32 * Math.sin(u * Math.PI);
    });
  });
  return (
    <>
      {puffs.map((_, i) => (
        <sprite key={i} ref={(m) => { refs.current[i] = m; }}>
          <spriteMaterial map={puffTexture()} color="#ffffff" transparent opacity={0} depthWrite={false} />
        </sprite>
      ))}
    </>
  );
}

let puff: THREE.Texture | null = null;
/** a soft round dot, drawn once */
function puffTexture(): THREE.Texture {
  if (puff) return puff;
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d")!, grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grad.addColorStop(0, "rgba(255,255,255,1)");
  grad.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grad;
  g.fillRect(0, 0, 64, 64);
  puff = new THREE.CanvasTexture(c);
  return puff;
}
