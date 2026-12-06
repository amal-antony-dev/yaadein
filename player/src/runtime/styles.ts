// The gift's look (theme.style), defined in one place. A style decides how every component is drawn without the
// component knowing: its materials (materials.tsx), outlines round objects, how strong the light is, and a texture laid
// over the picture (paper, a watercolour wash, a soft haze). Mirrors yaadein/core/styles.py (the Python side
// validates the name and tells the Director what each one looks like); a test keeps the two lists the same.
//
// Components declare the styles they were made for (component.json "styles"). The two styles added later build on an
// older one's materials (`family`), so a component made for "pastel" also works in "watercolour" and one made for
// "toon" in "paper_cut": a style never needs new component versions.
import * as THREE from "three";

export type Material = "flat" | "toon" | "soft" | "wash" | "card";
export type Overlay = "paper" | "wash" | "haze";

export interface StyleDef {
  family: string;                         // the original style whose components it can use (itself for the first three)
  material: Material;
  /** colours: towards white (pastel), towards paper (watercolour), richer (paper-cut) */
  tint?: { to: string; amount: number };
  saturation: number;                     // 1 = as given
  light: { ambient: number; sun: number };   // multipliers of the theme's lighting
  outline?: { px: number; color: "ink" | "shade" | "edge"; alpha: number };   // edge: the pale core of cut card
  overlay?: Overlay;
}

export const STYLES: Record<string, StyleDef> = {
  low_poly:   { family: "low_poly", material: "flat", saturation: 1, light: { ambient: 1, sun: 1 } },
  toon:       { family: "toon", material: "toon", saturation: 1.1, light: { ambient: 1.05, sun: 1.15 },
                outline: { px: 2.2, color: "ink", alpha: 1 } },
  pastel:     { family: "pastel", material: "soft", tint: { to: "#ffffff", amount: 0.35 }, saturation: 0.9,
                light: { ambient: 1.3, sun: 0.75 }, overlay: "haze" },
  watercolour: { family: "pastel", material: "wash", tint: { to: "#fffaf0", amount: 0.22 }, saturation: 1.2,
                light: { ambient: 0.9, sun: 0.75 }, outline: { px: 1.3, color: "shade", alpha: 0.5 }, overlay: "wash" },
  paper_cut:  { family: "toon", material: "card", saturation: 1.2, light: { ambient: 1.0, sun: 1.1 },
                outline: { px: 2.4, color: "edge", alpha: 1 }, overlay: "paper" },
};
export const DEFAULT_STYLE = "low_poly";

/** The style's definition; an unknown name plays as low_poly (the validator stops that before a gift ships). */
export function styleOf(name: string): { id: string; def: StyleDef } {
  return STYLES[name] ? { id: name, def: STYLES[name] } : { id: DEFAULT_STYLE, def: STYLES[DEFAULT_STYLE] };
}

/** A colour as the style paints it. */
export function styleColor(color: THREE.Color, def: StyleDef): THREE.Color {
  const c = color.clone();
  if (def.tint) c.lerp(new THREE.Color(def.tint.to), def.tint.amount);
  if (def.saturation !== 1) {
    const hsl = { h: 0, s: 0, l: 0 };
    c.getHSL(hsl);
    c.setHSL(hsl.h, Math.min(1, hsl.s * def.saturation), hsl.l);
  }
  return c;
}
