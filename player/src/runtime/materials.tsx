// The gift's style (theme.style) as materials. Components ask for a colour ROLE and get the right material for the
// style, so the same component looks low-poly, toon or pastel without changing its code.
import { createContext, useContext, useMemo } from "react";
import * as THREE from "three";
import type { Look } from "./theme";

export type ColorRole = "base" | "floor" | "wall" | "accent" | "text" | "wood" | "fabric" | "metal" | "glass" | "plant" | "light";

export interface StyleInfo { style: string; look: Look }
export const StyleContext = createContext<StyleInfo | null>(null);
export function useStyle(): StyleInfo {
  const s = useContext(StyleContext);
  if (!s) throw new Error("useStyle outside a gift");
  return s;
}

const FIXED: Partial<Record<ColorRole, string>> = { wood: "#8a5a3b", fabric: "#9c4f4f", metal: "#9aa3ad", glass: "#bfe3ff",
                                                     plant: "#4f8f4a", light: "#ffd27a" };

export function roleColor(look: Look, role: ColorRole): THREE.Color {
  const theme: Partial<Record<ColorRole, string>> = { base: look.background, floor: look.floor, wall: look.wall,
                                                     accent: look.accent, text: look.text };
  const c = new THREE.Color(theme[role] ?? FIXED[role] ?? look.wall);
  // fixed colours lean a little towards the palette so everything belongs to the same picture
  if (!theme[role]) c.lerp(new THREE.Color(look.accent), 0.12);
  return c;
}

let toonGradient: THREE.DataTexture | null = null;
function gradient(): THREE.DataTexture {
  if (!toonGradient) {
    toonGradient = new THREE.DataTexture(new Uint8Array([90, 170, 255]), 3, 1, THREE.RedFormat);
    toonGradient.minFilter = toonGradient.magFilter = THREE.NearestFilter;
    toonGradient.needsUpdate = true;
  }
  return toonGradient;
}

/** <mesh><boxGeometry/><StyledMaterial role="wood" /></mesh> */
export function StyledMaterial({ role, emissive = 0, opacity = 1 }: { role: ColorRole; emissive?: number; opacity?: number }) {
  const { style, look } = useStyle();
  const color = useMemo(() => {
    const c = roleColor(look, role);
    return style === "pastel" ? c.clone().lerp(new THREE.Color("#ffffff"), 0.35) : c;
  }, [look, role, style]);
  const transparent = opacity < 1 || role === "glass";
  const alpha = role === "glass" ? Math.min(opacity, 0.35) : opacity;
  if (style === "toon")
    return <meshToonMaterial color={color} gradientMap={gradient()} emissive={color} emissiveIntensity={emissive}
                             transparent={transparent} opacity={alpha} />;
  return <meshStandardMaterial color={color} flatShading={style === "low_poly"} roughness={style === "pastel" ? 1 : 0.85}
                               metalness={role === "metal" ? 0.4 : 0} emissive={color} emissiveIntensity={emissive}
                               transparent={transparent} opacity={alpha} />;
}
