// kit:fx/glow_grow@1: a soft glow that grows around its target over `seconds`, with a few motes of light rising
// through it, then stays. Played by an "effect" cue; `at` is the target (the runtime reports effect_done).
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { rng, softDot, type FxProps } from "@yaadein/runtime";

const COLOUR = { warm: "#ffb85c", gold: "#ffd36b", soft_white: "#fff6e8" } as const;

export default function GlowGrow({ params, at = [0, 1, -1], seconds = 2.5, seed, quality }: FxProps<{ color?: keyof typeof COLOUR }>) {
  const color = COLOUR[params.color ?? "warm"];
  const halo = useRef<THREE.Sprite>(null), core = useRef<THREE.Sprite>(null);
  const motes = useRef<(THREE.Sprite | null)[]>([]);
  const t0 = useRef<number | null>(null);
  const rising = useMemo(() => {
    const r = rng(`${seed}:glow`);
    return Array.from({ length: quality === "low" ? 6 : 12 }, () => ({ x: (r() - 0.5) * 0.5, z: (r() - 0.5) * 0.5, phase: r(), speed: 0.25 + r() * 0.2 }));
  }, [seed, quality]);

  useFrame(({ clock }) => {
    if (t0.current === null) t0.current = clock.elapsedTime;
    const u = Math.min(1, (clock.elapsedTime - t0.current) / seconds), k = u * u * (3 - 2 * u);
    const breathe = 1 + 0.04 * Math.sin(clock.elapsedTime * 1.6);
    halo.current?.scale.setScalar((0.25 + 0.9 * k) * breathe);
    if (halo.current) (halo.current.material as THREE.SpriteMaterial).opacity = 0.45 * k;
    core.current?.scale.setScalar((0.08 + 0.22 * k) * breathe);
    if (core.current) (core.current.material as THREE.SpriteMaterial).opacity = 0.6 * k;
    rising.forEach((m, i) => {
      const s = motes.current[i];
      if (!s) return;
      const v = (clock.elapsedTime * m.speed + m.phase) % 1;
      s.position.set(m.x * (0.4 + k), -0.2 + v * 0.9, m.z * (0.4 + k));
      (s.material as THREE.SpriteMaterial).opacity = k * Math.sin(v * Math.PI) * 0.9;
    });
  });

  return (
    <group position={at}>
      <sprite ref={halo}><spriteMaterial map={softDot()} color={color} transparent opacity={0} depthWrite={false} blending={THREE.AdditiveBlending} /></sprite>
      <sprite ref={core}><spriteMaterial map={softDot()} color="#ffffff" transparent opacity={0} depthWrite={false} blending={THREE.AdditiveBlending} /></sprite>
      {rising.map((_, i) => (
        <sprite key={i} ref={(s) => { motes.current[i] = s; }} scale={0.05}>
          <spriteMaterial map={softDot()} color={color} transparent opacity={0} depthWrite={false} blending={THREE.AdditiveBlending} />
        </sprite>
      ))}
    </group>
  );
}
