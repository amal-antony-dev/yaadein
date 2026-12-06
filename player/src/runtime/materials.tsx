// The gift's style (theme.style) as materials. Components ask for a colour ROLE and get the right material for the
// style, so the same component looks low-poly, toon, pastel, watercolour or paper-cut without changing its code
// (the styles themselves: styles.ts).
import { createContext, useContext, useEffect, useMemo } from "react";
import * as THREE from "three";
import { styleColor, styleOf } from "./styles";
import { cardTexture, washTexture } from "./textures";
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
                                                     plant: "#3f8c55", light: "#ffd27a" };

export function roleColor(look: Look, role: ColorRole): THREE.Color {
  const theme: Partial<Record<ColorRole, string>> = { base: look.background, floor: look.floor, wall: look.wall,
                                                     accent: look.accent, text: look.text };
  const c = new THREE.Color(theme[role] ?? FIXED[role] ?? look.wall);
  // fixed colours lean a little towards the palette so everything belongs to the same picture
  if (!theme[role]) c.lerp(new THREE.Color(look.accent), role === "plant" ? 0.05 : 0.1);
  return c;
}

const gradients = new Map<number, THREE.DataTexture>();
/** Toon shading in hard steps: 3 for toon, 2 for paper-cut (a lit side and a shaded side, like folded card). */
function gradient(steps: number[]): THREE.DataTexture {
  const key = steps.length;
  let t = gradients.get(key);
  if (!t) {
    t = new THREE.DataTexture(new Uint8Array(steps), steps.length, 1, THREE.RedFormat);
    t.minFilter = t.magFilter = THREE.NearestFilter;
    t.needsUpdate = true;
    gradients.set(key, t);
  }
  return t;
}

/** The style's material for a colour, as an object (for loaded models). Same rules as <StyledMaterial>. */
export function styledMaterial(color: THREE.Color, style: string, opts: { emissive?: number; opacity?: number; metal?: boolean } = {}): THREE.Material {
  const { def } = styleOf(style);
  const c = styleColor(color, def);
  const opacity = opts.opacity ?? 1;
  const common = { color: c, emissive: c, emissiveIntensity: opts.emissive ?? 0, transparent: opacity < 1, opacity };
  switch (def.material) {
    case "toon": return new THREE.MeshToonMaterial({ ...common, gradientMap: gradient([90, 170, 255]) });
    case "card": return new THREE.MeshToonMaterial({ ...common, gradientMap: gradient([150, 255]), map: opacity < 1 ? null : cardTexture() });
    // paint is lit softly: part of its colour glows through whatever the light does, so hues stay clear, not muddy
    case "wash": return new THREE.MeshLambertMaterial({ ...common, emissiveIntensity: Math.max(opts.emissive ?? 0, 0.35),
                                                        map: opacity < 1 ? null : washTexture() });
    case "soft": return new THREE.MeshStandardMaterial({ ...common, roughness: 1, metalness: opts.metal ? 0.3 : 0 });
    default: return new THREE.MeshStandardMaterial({ ...common, flatShading: true, roughness: 0.85, metalness: opts.metal ? 0.4 : 0 });
  }
}

/** <mesh><boxGeometry/><StyledMaterial role="wood" /></mesh> */
export function StyledMaterial({ role, emissive = 0, opacity = 1 }: { role: ColorRole; emissive?: number; opacity?: number }) {
  const { style, look } = useStyle();
  const transparent = opacity < 1 || role === "glass";
  const alpha = role === "glass" ? Math.min(opacity, 0.35) : opacity;
  const material = useMemo(() => {
    const m = styledMaterial(roleColor(look, role), style, { emissive, opacity: alpha, metal: role === "metal" });
    m.transparent = transparent;
    return m;
  }, [look, role, style, emissive, alpha, transparent]);
  useEffect(() => () => material.dispose(), [material]);
  return <primitive object={material} attach="material" />;
}
