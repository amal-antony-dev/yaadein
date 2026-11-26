// Small textures drawn once in code and shared by components (no image files).
import * as THREE from "three";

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
