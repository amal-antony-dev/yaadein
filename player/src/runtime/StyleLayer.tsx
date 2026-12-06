// What a style adds on top of the materials (styles.ts):
//  - <Outlines>, in the canvas: an ink line round every solid object (toon, paper-cut, watercolour). An "inverted
//    hull": the object drawn again, its back faces only, pushed outwards by a fixed number of PIXELS, so lines are
//    the same width near and far. Large meshes (walls, floors, the sky) are left alone: a line round a room isn't one.
//  - <StyleOverlay>, over the canvas and under the texts: a paper grain, a watercolour wash, a soft haze. CSS only.
// The player reports what it applied (window.__yaadein.style), so the verifier can check a gift renders in its look.
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { StyleDef } from "./styles";
import type { Look } from "./theme";

const MAX_RADIUS = 2.5;          // metres: anything bigger is architecture, not an object
const noRaycast = () => {};

function outlineMaterial(px: number, color: THREE.Color, alpha: number): THREE.MeshBasicMaterial {
  const m = new THREE.MeshBasicMaterial({ color, side: THREE.BackSide, transparent: alpha < 1, opacity: alpha, depthWrite: alpha >= 1 });
  m.onBeforeCompile = (shader) => {
    shader.uniforms.outlinePx = { value: px };
    shader.uniforms.outlineRes = { value: new THREE.Vector2(1, 1) };
    m.userData.shader = shader;
    shader.vertexShader = shader.vertexShader
      .replace("void main() {", "uniform float outlinePx;\nuniform vec2 outlineRes;\nvoid main() {")
      .replace("#include <project_vertex>", `#include <project_vertex>
        vec4 clipNormal = projectionMatrix * modelViewMatrix * vec4(normal, 0.0);
        vec2 dir = clipNormal.xy;
        if (dot(dir, dir) > 1e-10) gl_Position.xy += normalize(dir) * outlinePx * 2.0 / outlineRes * gl_Position.w;`);
  };
  return m;
}

export function Outlines({ def, look }: { def: StyleDef; look: Look }) {
  const scene = useThree((s) => s.scene);
  const size = useThree((s) => s.size);
  const frame = useRef(0);
  const hulls = useRef<THREE.Mesh[]>([]);
  const material = useMemo(() => {
    if (!def.outline) return null;
    // ink: a near-black from the palette; shade: the darker side of the background; edge: pale card
    const base = new THREE.Color(look.background);
    const c = def.outline.color === "ink" ? base.clone().lerp(new THREE.Color("#120d0a"), 0.8)
            : def.outline.color === "edge" ? new THREE.Color("#fbf3e4") : base.clone().multiplyScalar(0.45);
    return outlineMaterial(def.outline.px, c, def.outline.alpha);
  }, [def, look]);
  useEffect(() => () => material?.dispose(), [material]);

  useFrame(() => {
    if (!material) return;
    const shader = material.userData.shader;
    if (shader) shader.uniforms.outlineRes.value.set(size.width, size.height);     // CSS pixels
    // an object fading in or out (a reveal) has no line until it is solid again
    hulls.current = hulls.current.filter((h) => h.parent);
    for (const h of hulls.current) {
      const m = (h.parent as THREE.Mesh).material as THREE.Material;
      h.visible = !m.transparent || m.opacity >= 0.99;
    }
    if (frame.current++ % 20) return;                // new objects appear with scenes and reveals: look a few times a second
    let count = 0;
    const found: THREE.Mesh[] = [];
    scene.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      if (mesh.userData.outline) { count++; return; }
      if (mesh.userData.outlined !== undefined) return;
      found.push(mesh);
    });
    for (const mesh of found) {
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      if (mats.some((m) => m?.transparent && m.opacity < 0.99)) continue;   // see-through now (glass, a fade): look again later
      if (!wantsOutline(mesh)) { mesh.userData.outlined = false; continue; }
      const hull = new THREE.Mesh(mesh.geometry, material);
      hull.userData.outline = true;
      hull.raycast = noRaycast;                        // never in the way of a tap or the verifier's framing check
      hull.renderOrder = mesh.renderOrder;
      mesh.add(hull);
      hulls.current.push(hull);
      mesh.userData.outlined = true;
      count++;
    }
    const hook = (window as any).__yaadein;
    if (hook?.style) hook.style.outlines = count;
  });
  return null;
}

function wantsOutline(mesh: THREE.Mesh): boolean {
  if ((mesh as any).isInstancedMesh || (mesh as any).isSkinnedMesh || mesh.userData.noOutline) return false;
  const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
  if (mats.some((m) => !m || m.side !== THREE.FrontSide || (m as any).isMeshBasicMaterial
                        || (m as any).isShaderMaterial || (m as any).isPointsMaterial)) return false;
  const g = mesh.geometry;
  if (!g.attributes.normal) return false;
  if (!g.boundingSphere) g.computeBoundingSphere();
  const s = new THREE.Vector3();
  mesh.getWorldScale(s);
  const r = (g.boundingSphere?.radius ?? 0) * Math.max(s.x, s.y, s.z);
  if (r > MAX_RADIUS) return false;
  // flat things (a plane, a card) have no back to draw a hull from
  if (!g.boundingBox) g.computeBoundingBox();
  const d = g.boundingBox!.getSize(new THREE.Vector3());
  return Math.min(d.x, d.y, d.z) > 1e-4;
}

export function StyleOverlay({ def }: { def: StyleDef }) {
  return def.overlay ? <div className={`style-overlay overlay-${def.overlay}`} aria-hidden data-testid="style-overlay" /> : null;
}
