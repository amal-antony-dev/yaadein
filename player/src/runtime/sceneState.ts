// The live state of the current scene, driven by the timeline. A tiny store (no library): React reads it with
// useSyncExternalStore; the timeline writes it.
import { useSyncExternalStore } from "react";
import type { Cue } from "./types";

export interface ShownText { id: string; style: string; on: string }
export interface CameraMove { cue: Cue; key: number }
export interface ActiveEffect { cue: Cue; key: number }

export interface SceneState {
  texts: ShownText[];
  hints: Record<string, string>;          // prop id -> "tap" | "hold"
  animations: Record<string, { name: string; key: number }>;
  camera: CameraMove | null;
  effects: ActiveEffect[];
  canContinue: boolean;
}

const empty = (): SceneState => ({ texts: [], hints: {}, animations: {}, camera: null, effects: [], canContinue: false });

export class SceneStore {
  private state: SceneState = empty();
  private listeners = new Set<() => void>();
  get = () => this.state;
  subscribe = (fn: () => void) => (this.listeners.add(fn), () => this.listeners.delete(fn));
  set(update: (s: SceneState) => Partial<SceneState>) {
    this.state = { ...this.state, ...update(this.state) };
    this.listeners.forEach((fn) => fn());
  }
  reset() { this.state = empty(); this.listeners.forEach((fn) => fn()); }
}

export function useSceneState(store: SceneStore): SceneState {
  return useSyncExternalStore(store.subscribe, store.get);
}

// Scene events: start, camera_done, effect_done, tap:<prop>, hold:<prop>, start+Ns (timers).
export class EventBus {
  private handlers = new Map<string, Array<() => void>>();
  readonly log: string[] = [];
  on(event: string, fn: () => void) {
    const list = this.handlers.get(event) ?? [];
    list.push(fn);
    this.handlers.set(event, list);
  }
  emit(event: string) {
    this.log.push(event);
    (window as any).__yaadein?.events.push(event);
    (this.handlers.get(event) ?? []).forEach((fn) => fn());
  }
  clear() { this.handlers.clear(); }
}
