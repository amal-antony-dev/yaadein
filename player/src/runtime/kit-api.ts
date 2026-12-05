// The ONLY module kit components import from the runtime (plus react, three, @react-three/fiber, @react-three/drei).
// Keep it small and stable: every published gift pins a player version, and components are written against this.
export { Anchor } from "./anchors";
export { StyledMaterial, useStyle, type ColorRole } from "./materials";
export { KitModel } from "./model";
export { rng } from "./rng";
export { softDot, wrapAroundView } from "./textures";
export { useFaceCamera, usePhoto, usePrint, type PhotoInfo } from "./photos";
export { HANDWRITTEN } from "./theme";
export { particleScale } from "./quality";
export type { Quality } from "./quality";
export type { Look } from "./theme";

import type { Quality } from "./quality";
import type { Look } from "./theme";

interface Base<P> { params: P; look: Look; style: string; quality: Quality; seed: string }

/** An environment: draws a place and registers EVERY anchor its component.json declares, with <Anchor>. */
export type EnvProps<P = Record<string, any>> = Base<P>;

/** A prop: draws an object at its anchor (origin = the anchor; +y is up). Plays `animation` when its key changes. */
export interface PropProps<P = Record<string, any>> extends Base<P> {
  animation?: { name: string; key: number };
  highlighted: boolean;
}

/** An effect. Scene-wide (particles, weather...) when listed in a scene's effects; or played by an "effect" cue, then
 *  `at` is the cue's target (an anchor or a prop) and `seconds` how long it plays (the runtime reports effect_done). */
export interface FxProps<P = Record<string, any>> extends Base<P> {
  at?: [number, number, number];
  seconds?: number;
}

export { useSceneFog } from "./fog";
export { GradientSky } from "./sky";
export { MusicTrack, type MusicProps } from "./music";
