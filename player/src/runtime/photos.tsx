// The sender's photos, for kit components: usePhoto("p1") gives the photo as a texture, its aspect (width / height)
// and its caption (the editable's current words). The files come from the gift's media/ folder (local, tests, the
// sender's preview) or from the signed links the server returned after the lock (a published gift); a published
// gift's photos are fetched once, right after the lock opens, so a link expiring later can't break a scene.
import { useFrame } from "@react-three/fiber";
import { createContext, useContext, useEffect, useState, type RefObject } from "react";
import * as THREE from "three";
import type { Manifest } from "./types";

export interface PhotoInfo { texture: THREE.Texture | null; aspect: number; caption: string }
interface Photos { manifest: Manifest; url: (file: string) => string }

export const PhotoContext = createContext<Photos | null>(null);
const cache = new Map<string, Promise<THREE.Texture>>();

function load(url: string): Promise<THREE.Texture> {
  let p = cache.get(url);
  if (!p) {
    const hook = (window as any).__yaadein;
    p = new THREE.TextureLoader().loadAsync(url).then((t) => {
      t.colorSpace = THREE.SRGBColorSpace;
      t.anisotropy = 4;
      hook?.photos?.loaded.push(url);
      return t;
    }, (e) => {
      hook?.photos?.failed.push(url);          // the verifier's play-through reports a photo that never loads
      throw e;
    });
    cache.set(url, p);
  }
  return p;
}

/** One of the gift's photos. `texture` is null until it has loaded (draw a blank card meanwhile); an id that isn't
 *  a photo of this gift gives a blank card for good (the validator stops that before a gift ships). */
export function usePhoto(id: string | undefined): PhotoInfo {
  const ctx = useContext(PhotoContext);
  const photo = id && ctx ? ctx.manifest.photos?.[id] : undefined;
  const [texture, setTexture] = useState<THREE.Texture | null>(null);
  useEffect(() => {
    if (!photo || !ctx) return;
    let live = true;
    load(ctx.url(photo.file)).then((t) => { if (live) setTexture(t); }).catch(() => {});
    return () => { live = false; };
  }, [photo, ctx]);
  return {
    texture,
    aspect: photo ? photo.width / photo.height : 1,
    caption: photo?.caption ? ctx?.manifest.editables[photo.caption]?.value ?? "" : "",
  };
}

/** A published gift: every media file fetched once, as local object URLs (the signed links expire in minutes). */
export async function localMedia(media: Record<string, string>): Promise<Record<string, string>> {
  const out: Record<string, string> = {};
  await Promise.all(Object.entries(media).map(async ([name, url]) => {
    const r = await fetch(url);
    if (r.ok) out[name] = URL.createObjectURL(await r.blob());
  }));
  return out;
}

/** A photo drawn onto a canvas with a paper border and (optionally) a handwritten caption: one texture for a
 *  polaroid-style print. Returns null until the photo has loaded. */
export function usePrint(id: string | undefined, opts: { caption: boolean; font: string; paper?: string; ink?: string }) {
  const { texture, aspect, caption } = usePhoto(id);
  const [print, setPrint] = useState<THREE.CanvasTexture | null>(null);
  useEffect(() => {
    const img = texture?.image as (HTMLImageElement | ImageBitmap | undefined);
    if (!img) return;
    const W = 512, pad = 28, inner = W - pad * 2, bottom = opts.caption && caption ? 110 : pad * 2.6;
    const c = document.createElement("canvas");
    c.width = W;
    c.height = Math.round(pad + inner + bottom);
    const g = c.getContext("2d")!;
    g.fillStyle = opts.paper ?? "#fbf8f1";
    g.fillRect(0, 0, c.width, c.height);
    // cover-fit the photo into a square window
    const iw = (img as any).width, ih = (img as any).height, s = Math.max(inner / iw, inner / ih);
    const sw = inner / s, sh = inner / s;
    g.drawImage(img as CanvasImageSource, (iw - sw) / 2, (ih - sh) / 2, sw, sh, pad, pad, inner, inner);
    if (opts.caption && caption) {
      g.fillStyle = opts.ink ?? "#3b3530";
      let size = 40;
      g.font = `${size}px ${opts.font}`;
      while (g.measureText(caption).width > inner && size > 18) g.font = `${(size -= 2)}px ${opts.font}`;
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.fillText(caption, W / 2, pad + inner + bottom / 2, inner);
    }
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    setPrint(t);
    return () => t.dispose();
  }, [texture, caption, opts.caption, opts.font, opts.paper, opts.ink]);
  return { print, aspect: print ? print.image.width / print.image.height : 512 / 580, photoAspect: aspect };
}

const _me = new THREE.Vector3(), _eye = new THREE.Vector3();
/** Turns a group (about its vertical axis) to face the camera, so a photo is never seen edge-on: anchors have a
 *  position but no direction. `follow` 0..1: how fully it turns (1 = square to the camera). */
export function useFaceCamera(ref: RefObject<THREE.Object3D | null>, follow = 1) {
  useFrame(({ camera }) => {
    const g = ref.current;
    if (!g) return;
    g.parent?.getWorldPosition(_me);
    camera.getWorldPosition(_eye);
    const target = Math.atan2(_eye.x - _me.x, _eye.z - _me.z) * follow;
    let d = target - g.rotation.y;
    d = Math.atan2(Math.sin(d), Math.cos(d));
    g.rotation.y += d * 0.15;                 // eases round as the camera moves
  });
}
