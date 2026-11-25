// M0.2 placeholders: stand-ins for real kit components (M0.3), honouring the same contract. Environments register
// their declared anchors; props are boxes sized to their footprint; effects are seeded particles. Every position
// below is fixed per anchor name, so placement is deterministic.
import { Html } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { Anchor } from "../runtime/anchors";
import { particleScale, type Quality } from "../runtime/quality";
import { rng } from "../runtime/rng";
import type { Look } from "../runtime/theme";
import type { KitEntry, Vec3 } from "../runtime/types";

/** Fixed layout of an environment's anchors: viewpoints around the front, points in a row, surfaces near their
 *  parent point ("seat_left.table" sits by "seat_left"), "sky" high and far. */
export function layoutAnchors(entry: KitEntry): Record<string, Vec3> {
  const out: Record<string, Vec3> = {};
  const names = Object.keys(entry.anchors);
  const of = (k: string) => names.filter((n) => entry.anchors[n].kind === k);
  of("viewpoint").forEach((n, i) => (out[n] = [[0, 3.2, -3.2][i % 3] ?? 0, 1.6 + 0.2 * (i % 2), 4.2 - 0.4 * i]));
  of("point").forEach((n, i, all) => (out[n] = [(i - (all.length - 1) / 2) * 1.6, 1.0, -1.2]));
  of("surface").forEach((n, i, all) => {
    if (/sky/.test(n)) return void (out[n] = [0, 4.2, -7]);
    const parent = n.includes(".") ? out[n.split(".")[0]] : undefined;
    out[n] = parent ? [parent[0], 0.75, parent[2] - 0.35] : [(i - (all.length - 1) / 2) * 1.4, 1.2, -2.6];
  });
  return out;
}

export function PlaceholderEnv({ entry, look, debug }: { entry: KitEntry; look: Look; debug: boolean }) {
  const spots = useMemo(() => layoutAnchors(entry), [entry]);
  return (
    <group>
      <mesh rotation-x={-Math.PI / 2} receiveShadow>
        <planeGeometry args={[16, 16]} />
        <meshStandardMaterial color={look.floor} />
      </mesh>
      <mesh position={[0, 2.5, -4]}>
        <boxGeometry args={[12, 5, 0.2]} />
        <meshStandardMaterial color={look.wall} />
      </mesh>
      {Object.entries(spots).map(([name, pos]) => {
        const a = entry.anchors[name];
        return (
          <Anchor key={name} name={name} position={pos}>
            {a.kind === "surface" && !/sky/.test(name) && (
              <mesh position={[0, -0.03, 0]}>
                <boxGeometry args={[a.size?.[0] ?? 0.5, 0.06, a.size?.[1] ?? 0.4]} />
                <meshStandardMaterial color={look.wall} />
              </mesh>
            )}
            {a.kind === "point" && (
              <mesh position={[0, -0.5, 0]}>
                <boxGeometry args={[0.6, 0.9, 0.6]} />
                <meshStandardMaterial color={look.floor} />
              </mesh>
            )}
            {debug && <Html center className="debug-anchor">{name}</Html>}
          </Anchor>
        );
      })}
    </group>
  );
}

export function PlaceholderProp({ entry, look, animation, hint, onPointerDown, onPointerUp, name }: {
  entry: KitEntry; look: Look; animation?: { name: string; key: number }; hint?: string; name: string;
  onPointerDown: () => void; onPointerUp: () => void;
}) {
  const [w, d] = entry.footprint ?? [0.2, 0.2];
  const mesh = useRef<THREE.Mesh>(null);
  const started = useRef<{ key: number; t: number } | null>(null);
  useFrame(({ clock }) => {
    if (!mesh.current) return;
    if (animation && started.current?.key !== animation.key) started.current = { key: animation.key, t: clock.elapsedTime };
    const t = started.current ? clock.elapsedTime - started.current.t : 99;
    const bounce = t < 0.6 ? Math.sin((t / 0.6) * Math.PI) * 0.25 : 0;
    mesh.current.scale.setScalar(1 + bounce);
    mesh.current.position.y = 0.06 + bounce * 0.2;
  });
  return (
    <group>
      <mesh ref={mesh} name={`prop:${name}`} onPointerDown={(e) => (e.stopPropagation(), onPointerDown())}
            onPointerUp={(e) => (e.stopPropagation(), onPointerUp())}>
        <boxGeometry args={[w, 0.12, d]} />
        <meshStandardMaterial color={look.accent} emissive={look.accent} emissiveIntensity={hint ? 0.35 : 0.1} />
      </mesh>
      {hint && (
        <Html center position={[0, 0.35, 0]}>
          <span className="hint" data-testid={`hint-${name}`}>{hint === "hold" ? "hold" : "tap"}</span>
        </Html>
      )}
    </group>
  );
}

export function PlaceholderParticles({ seed, density = "low", quality, color }: {
  seed: string; density?: string; quality: Quality; color: string;
}) {
  const count = Math.round(({ low: 60, medium: 140, high: 260 } as Record<string, number>)[density] * particleScale[quality]);
  const points = useRef<THREE.Points>(null);
  const positions = useMemo(() => {
    const r = rng(seed), arr = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) arr.set([(r() - 0.5) * 8, r() * 4, (r() - 0.5) * 6 - 1], i * 3);
    return arr;
  }, [seed, count]);
  useFrame((_, dt) => {
    const p = points.current?.geometry.attributes.position;
    if (!p) return;
    for (let i = 0; i < count; i++) {
      let y = p.getY(i) - dt * 0.12;
      if (y < 0) y = 4;
      p.setY(i, y);
    }
    p.needsUpdate = true;
  });
  return (
    <points ref={points}>
      <bufferGeometry><bufferAttribute attach="attributes-position" args={[positions, 3]} /></bufferGeometry>
      <pointsMaterial size={0.05} color={color} transparent opacity={0.8} />
    </points>
  );
}

/** A glow that grows at a position for `seconds`, then reports done (stand-in for kit:fx/glow_grow). */
export function PlaceholderGlow({ at, color, seconds = 2, onDone }: { at: THREE.Vector3; color: string; seconds?: number; onDone: () => void }) {
  const mesh = useRef<THREE.Mesh>(null);
  const t0 = useRef<number | null>(null);
  const done = useRef(false);
  useFrame(({ clock }) => {
    if (t0.current === null) t0.current = clock.elapsedTime;
    const k = Math.min(1, (clock.elapsedTime - t0.current) / seconds);
    mesh.current?.scale.setScalar(0.15 + k * 0.45);   // stays a contained glow around its target
    if (k >= 1 && !done.current) { done.current = true; onDone(); }
  });
  return (
    <mesh ref={mesh} position={at}>
      <sphereGeometry args={[0.5, 24, 16]} />
      <meshBasicMaterial color={color} transparent opacity={0.3} depthWrite={false} />
    </mesh>
  );
}
