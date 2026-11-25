// Runs a scene's timeline: each trigger (start, start+Ns, camera_done, effect_done, tap:<prop>, hold:<prop>) fires
// its cues once, in script order. Actions only change the scene state; components react to the state.
import type { EventBus, SceneStore } from "./sceneState";
import type { Cue, Scene } from "./types";

let key = 0;

export function runTimeline(scene: Scene, bus: EventBus, store: SceneStore, onSound: (cue: Cue) => void): () => void {
  const fired = new Set<string>();
  const byTrigger = new Map<string, Cue[]>();
  for (const cue of scene.timeline) byTrigger.set(cue.at, [...(byTrigger.get(cue.at) ?? []), cue]);

  for (const [trigger, cues] of byTrigger) {
    bus.on(trigger, () => {
      if (fired.has(trigger)) return;
      fired.add(trigger);
      cues.forEach((cue) => apply(cue, store, onSound));
    });
  }
  // a tap or hold on a prop clears its hint, even if no cue listens to it
  for (const prop of scene.props ?? []) {
    const clear = () => store.set((s) => ({ hints: Object.fromEntries(Object.entries(s.hints).filter(([k]) => k !== prop.id)) }));
    bus.on(`tap:${prop.id}`, clear);
    bus.on(`hold:${prop.id}`, clear);
  }

  const timers = [...byTrigger.keys()]
    .map((t) => /^start\+(\d+(?:\.\d+)?)s$/.exec(t))
    .filter((m): m is RegExpExecArray => !!m)
    .map((m) => window.setTimeout(() => bus.emit(m[0]), parseFloat(m[1]) * 1000));
  bus.emit("start");
  return () => timers.forEach((t) => clearTimeout(t));
}

function apply(cue: Cue, store: SceneStore, onSound: (cue: Cue) => void) {
  switch (cue.do) {
    case "camera":
      return store.set(() => ({ camera: { cue, key: ++key } }));
    case "show":
      return store.set((s) => ({ texts: [...s.texts.filter((t) => t.id !== cue.text), { id: cue.text!, style: cue.style!, on: cue.on! }] }));
    case "hint":
      return store.set((s) => ({ hints: { ...s.hints, [cue.target!]: cue.label ?? "tap" } }));
    case "play":
      return store.set((s) => ({ animations: { ...s.animations, [cue.target!]: { name: cue.animation!, key: ++key } } }));
    case "effect":
      return store.set((s) => ({ effects: [...s.effects, { cue, key: ++key }] }));
    case "sound":
      return onSound(cue);
    case "allow_continue":
      return store.set(() => ({ canContinue: true }));
  }
}
