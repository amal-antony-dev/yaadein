// Makes a prop easy to tap or hold, whatever component draws it: an invisible touch area larger than the prop,
// a clickable hint label, a hand cursor on hover, and a hold that survives small pointer drift.
import { Html } from "@react-three/drei";
import { useEffect, useRef, type ReactNode } from "react";
import type { EventBus } from "./sceneState";

const HOLD_MS = 700;

export function Interactive({ id, bus, hint, children, radius = 0.3 }: {
  id: string; bus: EventBus; hint?: string; children: ReactNode; radius?: number;
}) {
  const timer = useRef<number | undefined>(undefined);
  const state = useRef<"idle" | "down" | "held">("idle");

  const down = () => {
    state.current = "down";
    timer.current = window.setTimeout(() => { state.current = "held"; bus.emit(`hold:${id}`); }, HOLD_MS);
  };
  const up = () => {
    clearTimeout(timer.current);
    if (state.current === "down") bus.emit(`tap:${id}`);
    state.current = "idle";
  };
  // a release anywhere ends the press (the pointer may drift off the prop while holding)
  useEffect(() => {
    const release = () => { if (state.current !== "idle") up(); };
    window.addEventListener("pointerup", release);
    window.addEventListener("pointercancel", release);
    return () => { window.removeEventListener("pointerup", release); window.removeEventListener("pointercancel", release); clearTimeout(timer.current); };
  }, [bus, id]);

  const pointer = (on: boolean) => () => { document.body.style.cursor = on ? "pointer" : ""; };
  return (
    <group>
      {children}
      <mesh name={`hit:${id}`} position={[0, 0.1, 0]} onPointerDown={(e) => (e.stopPropagation(), down())}
            onPointerOver={pointer(true)} onPointerOut={pointer(false)}>
        <sphereGeometry args={[radius, 12, 8]} />
        <meshBasicMaterial transparent opacity={0} depthWrite={false} />
      </mesh>
      {hint && (
        <Html center position={[0, 0.35, 0]}>
          <button className="hint" data-testid={`hint-${id}`} onPointerDown={(e) => (e.preventDefault(), down())}>
            {hint === "hold" ? "hold" : "tap"}
          </button>
        </Html>
      )}
    </group>
  );
}
