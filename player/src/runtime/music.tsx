// Background music for a gift (Howler, Web Audio). Browsers only allow sound after a tap: Howler starts it at the
// first tap or key press (the unlock tap, a Continue, a prop). Fades in, loops, quiet while the tab is hidden.
import { Howl, Howler } from "howler";
import { useEffect, useRef } from "react";

export interface MusicProps { volume: number; muted: boolean }

export function MusicTrack({ src, volume, muted }: MusicProps & { src: string }) {
  const howl = useRef<Howl | null>(null);
  useEffect(() => {
    const h = new Howl({ src: [src], loop: true, volume: 0, html5: false });
    h.once("load", () => { h.play(); h.fade(0, volume, 3000); });
    howl.current = h;
    const onHide = () => Howler.mute(document.hidden || mutedRef.current);
    document.addEventListener("visibilitychange", onHide);
    return () => { document.removeEventListener("visibilitychange", onHide); h.unload(); };
  }, [src]);
  const mutedRef = useRef(muted);
  useEffect(() => { mutedRef.current = muted; Howler.mute(muted || document.hidden); }, [muted]);
  useEffect(() => { howl.current?.volume(volume); }, [volume]);
  return null;
}
