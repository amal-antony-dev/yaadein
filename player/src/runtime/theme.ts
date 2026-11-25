// The gift's theme, as colours and light the components read (components never hard-code their colours).
import * as THREE from "three";
import type { Theme } from "./types";

export interface Look {
  background: string; floor: string; wall: string; accent: string; text: string;
  ambient: { color: string; intensity: number }; sun: { color: string; intensity: number; position: [number, number, number] };
}

const LIGHT: Record<Theme["lighting"], Pick<Look, "ambient" | "sun">> = {
  warm:    { ambient: { color: "#ffe2c0", intensity: 0.7 }, sun: { color: "#ffb36b", intensity: 1.6, position: [4, 6, 3] } },
  cool:    { ambient: { color: "#cfe3ff", intensity: 0.7 }, sun: { color: "#d6e8ff", intensity: 1.4, position: [-4, 6, 3] } },
  dusk:    { ambient: { color: "#c9a6ff", intensity: 0.55 }, sun: { color: "#ff8a5c", intensity: 1.3, position: [6, 2, -2] } },
  night:   { ambient: { color: "#6f7cff", intensity: 0.35 }, sun: { color: "#a9b8ff", intensity: 0.6, position: [-3, 5, 2] } },
  morning: { ambient: { color: "#fff4e0", intensity: 0.8 }, sun: { color: "#fff1c9", intensity: 1.7, position: [5, 7, 4] } },
  neutral: { ambient: { color: "#ffffff", intensity: 0.7 }, sun: { color: "#ffffff", intensity: 1.3, position: [4, 6, 3] } },
};

export function look(theme: Theme): Look {
  const [base, accent, light] = [theme.palette[0], theme.palette[1], theme.palette[theme.palette.length - 1]];
  const mix = (a: string, b: string, t: number) => "#" + new THREE.Color(a).lerp(new THREE.Color(b), t).getHexString();
  return { background: base, floor: mix(base, light, 0.25), wall: mix(base, light, 0.55), accent, text: light, ...LIGHT[theme.lighting] };
}

export const FONTS: Record<Theme["font"], string> = {
  serif_soft: `Georgia, "Iowan Old Style", "Palatino Linotype", serif`,
  sans_clean: `system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`,
  handwritten: `"Segoe Print", "Bradley Hand", "Comic Neue", cursive`,
  rounded: `"Nunito", "Varela Round", system-ui, sans-serif`,
};
export const HANDWRITTEN = FONTS.handwritten;
