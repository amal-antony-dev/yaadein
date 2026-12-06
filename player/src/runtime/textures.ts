// Small textures drawn once in code and shared by components (no image files).
import * as THREE from "three";
import { rng } from "./rng";

let dot: THREE.Texture | null = null;
/** A soft round dot: white in the middle, fading to clear at the edge. For sprites, particles and glows. */
export function softDot(): THREE.Texture {
  if (dot) return dot;
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d")!, grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grad.addColorStop(0, "rgba(255,255,255,1)");
  grad.addColorStop(0.35, "rgba(255,255,255,.55)");
  grad.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grad;
  g.fillRect(0, 0, 64, 64);
  dot = new THREE.CanvasTexture(c);
  return dot;
}

/** Keeps world-space particles inside a box in front of the camera by wrapping them around its edges, so a
 *  scene-wide effect fills the view anywhere and still moves with real parallax. */
export function wrapAroundView(pos: THREE.BufferAttribute, camera: THREE.Camera, size: [number, number, number], ahead = 2) {
  const c = camera.getWorldDirection(_v).multiplyScalar(ahead).add(camera.position);
  for (let i = 0; i < pos.count; i++) {
    pos.setXYZ(i, wrap(pos.getX(i), c.x, size[0]), wrap(pos.getY(i), c.y, size[1]), wrap(pos.getZ(i), c.z, size[2]));
  }
}
const _v = new THREE.Vector3();
const wrap = (x: number, centre: number, size: number) => centre - size / 2 + ((((x - centre + size / 2) % size) + size) % size);

// Surface textures for the styles (materials.tsx): grey, multiplied with the material's colour, tiling. Drawn once.
const surfaces = new Map<string, THREE.Texture>();
function surface(name: string, draw: (g: CanvasRenderingContext2D, size: number, r: () => number) => void): THREE.Texture {
  let t = surfaces.get(name);
  if (t) return t;
  const size = 256, c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d")!;
  g.fillStyle = "#fff";
  g.fillRect(0, 0, size, size);
  draw(g, size, rng(name));
  t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  surfaces.set(name, t);
  return t;
}

/** Watercolour: soft pools of pigment (drawn at the tile's edges too, so it tiles) and a fine granulation. */
export function washTexture(): THREE.Texture {
  return surface("wash", (g, size, r) => {
    for (let i = 0; i < 26; i++) {
      const x = r() * size, y = r() * size, rad = 30 + r() * 70, a = 0.03 + r() * 0.05;
      for (const dx of [-size, 0, size]) for (const dy of [-size, 0, size]) {
        const grad = g.createRadialGradient(x + dx, y + dy, rad * 0.2, x + dx, y + dy, rad);
        grad.addColorStop(0, `rgba(60,60,70,${a})`);
        grad.addColorStop(0.8, `rgba(60,60,70,${a * 0.6})`);    // pigment gathers at the edge of a pool
        grad.addColorStop(1, "rgba(60,60,70,0)");
        g.fillStyle = grad;
        g.fillRect(0, 0, size, size);
      }
    }
    grain(g, size, r, 0.05);
  });
}

/** Paper-cut: card with a faint fibre. */
export function cardTexture(): THREE.Texture {
  return surface("card", (g, size, r) => {
    g.strokeStyle = "rgba(80,70,60,0.09)";
    for (let i = 0; i < 420; i++) {
      const x = r() * size, y = r() * size, a = r() * Math.PI, l = 4 + r() * 14;
      g.beginPath();
      g.moveTo(x, y);
      g.lineTo(x + Math.cos(a) * l, y + Math.sin(a) * l);
      g.stroke();
    }
    grain(g, size, r, 0.06);
  });
}

function grain(g: CanvasRenderingContext2D, size: number, r: () => number, strength: number) {
  const img = g.getImageData(0, 0, size, size);
  for (let i = 0; i < img.data.length; i += 4) {
    const d = (r() - 0.5) * 255 * strength;
    img.data[i] += d; img.data[i + 1] += d; img.data[i + 2] += d;
  }
  g.putImageData(img, 0, 0);
}
