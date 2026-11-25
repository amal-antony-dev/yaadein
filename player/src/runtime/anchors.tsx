// The anchor system: environment components register named spots (<Anchor name="seat_left" position={...} />);
// the runtime places props, text and camera moves on them. Placement is a lookup, never a guess (DESIGN.md §4.3).
import { createContext, useContext, useLayoutEffect, useRef, type ReactNode } from "react";
import * as THREE from "three";

export class AnchorRegistry {
  private spots = new Map<string, THREE.Vector3>();
  private waiting = new Set<() => void>();
  set(name: string, position: THREE.Vector3) {
    this.spots.set(name, position.clone());
    this.waiting.forEach((fn) => fn());
  }
  get(name: string): THREE.Vector3 | undefined { return this.spots.get(name); }
  has(name: string) { return this.spots.has(name); }
  names() { return [...this.spots.keys()]; }
  onChange(fn: () => void): () => void { this.waiting.add(fn); return () => { this.waiting.delete(fn); }; }
}

export const AnchorContext = createContext<AnchorRegistry | null>(null);

export function useAnchors(): AnchorRegistry {
  const reg = useContext(AnchorContext);
  if (!reg) throw new Error("useAnchors outside a scene");
  return reg;
}

/** Registers a named spot at its world position (so it works inside transformed groups). */
export function Anchor({ name, position, children }: { name: string; position: [number, number, number]; children?: ReactNode }) {
  const reg = useAnchors();
  const ref = useRef<THREE.Group>(null);
  useLayoutEffect(() => {
    if (!ref.current) return;
    ref.current.updateWorldMatrix(true, false);
    reg.set(name, ref.current.getWorldPosition(new THREE.Vector3()));
  }, [reg, name, position[0], position[1], position[2]]);
  return <group ref={ref} position={position}>{children}</group>;
}
