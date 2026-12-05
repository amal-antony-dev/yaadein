import type React from "react";
// Mirrors yaadein/core/schemas/scene.py (the Python side validates; the player trusts a validated script).

export type Vec3 = [number, number, number];

export interface ComponentUse { use: string; params?: Record<string, unknown> }
export interface Prop extends ComponentUse { id: string; at: string; offset?: Vec3 | null }
export interface Effect extends ComponentUse { id?: string | null; at?: string | null }

export type Action = "camera" | "show" | "hint" | "play" | "effect" | "sound" | "allow_continue";
export interface Cue {
  at: string; do: Action; use?: string; from?: string; to?: string; around?: string; seconds?: number;
  degrees?: number; text?: string; style?: string; on?: string; target?: string; animation?: string;
  label?: string; params?: Record<string, unknown>;
}

export interface Scene {
  id: string; title?: string; signature?: boolean; environment: ComponentUse; props?: Prop[];
  effects?: Effect[]; timeline: Cue[]; next?: ComponentUse | null;
}

export interface Theme {
  palette: string[]; lighting: "warm" | "cool" | "dusk" | "night" | "morning" | "neutral";
  style: string; font: "serif_soft" | "sans_clean" | "handwritten" | "rounded";
  music?: (ComponentUse & { volume?: number }) | null;
}

export interface Script {
  format: 1; player: string; target: "both" | "desktop"; theme: Theme; flow: "tap_to_continue";
  scenes: Scene[]; ending?: { text: string; style: string; then?: string | null } | null;
}

export interface Editable { value: string; kind?: "short-text" | "long-text"; max_chars: number; max_lines?: number | null }
export interface Photo { file: string; width: number; height: number; caption?: string | null }
export interface Manifest { editables: Record<string, Editable>; photos?: Record<string, Photo> }

export interface AnchorMeta { kind: "surface" | "point" | "viewpoint"; size?: [number, number] | null; holds?: number }
export interface KitEntry {
  kind: "env" | "prop" | "fx" | "cam" | "text" | "transition" | "music";
  anchors: Record<string, AnchorMeta>; footprint: [number, number] | null; animations: string[];
  component?: React.ComponentType<any>;   // the real component (lazy); absent = placeholder
}

export interface Credit { what: string; author: string; licence: string; source: string; via: string | null }

export const kitName = (ref: string) => ref.split("/")[1].split("@")[0];   // kit:cam/dolly@1 -> dolly
