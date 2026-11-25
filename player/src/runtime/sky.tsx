// A gradient sky dome for outdoor components: `horizon` colour at the horizon blending to `top` overhead (and `below`
// under the horizon). Drawn behind everything, unaffected by fog.
import { useMemo } from "react";
import * as THREE from "three";

export function GradientSky({ top, horizon, below, radius = 200 }: { top: string; horizon: string; below?: string; radius?: number }) {
  const geometry = useMemo(() => {
    const g = new THREE.SphereGeometry(radius, 32, 24);
    const t = new THREE.Color(top), h = new THREE.Color(horizon), b = new THREE.Color(below ?? horizon);
    const colors = new Float32Array(g.attributes.position.count * 3);
    const c = new THREE.Color();
    for (let i = 0; i < g.attributes.position.count; i++) {
      const y = g.attributes.position.getY(i) / radius;               // -1 .. 1
      if (y >= 0) c.copy(h).lerp(t, Math.pow(Math.min(1, y * 1.6), 0.7));
      else c.copy(h).lerp(b, Math.min(1, -y * 4));
      colors.set([c.r, c.g, c.b], i * 3);
    }
    g.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    return g;
  }, [top, horizon, below, radius]);
  return (
    <mesh geometry={geometry} renderOrder={-1}>
      <meshBasicMaterial vertexColors side={THREE.BackSide} fog={false} depthWrite={false} />
    </mesh>
  );
}
