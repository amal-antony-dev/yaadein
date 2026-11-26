// Loads a kit model file (GLB, meshopt-compressed, stored in the component's models/ folder) and fits it to the kit:
// scaled to `height` metres with its base centred on the origin, and repainted in the gift's style (each original
// colour kept but leaned a little towards the palette), so downloaded models sit with code-built ones.
//   const url = new URL("./models/plant.glb", import.meta.url).href;   <KitModel url={url} height={0.6} />
import { useGLTF } from "@react-three/drei";
import type { ThreeElements } from "@react-three/fiber";
import { useMemo } from "react";
import * as THREE from "three";
import { styledMaterial, useStyle } from "./materials";

export function KitModel({ url, height, tint, ...group }: {
  url: string; height: number; tint?: string;
} & Omit<ThreeElements["group"], "children">) {
  const { scene } = useGLTF(url, false, true);   // never Draco: its decoder would load from a CDN
  const { style, look } = useStyle();
  const object = useMemo(() => {
    const root = scene.clone(true);
    const box = new THREE.Box3().setFromObject(root);
    const size = box.getSize(new THREE.Vector3()), centre = box.getCenter(new THREE.Vector3());
    const k = height / (size.y || 1);
    const fitted = new THREE.Group();
    root.position.set(-centre.x, -box.min.y, -centre.z);
    fitted.add(root);
    fitted.scale.setScalar(k);
    const accent = new THREE.Color(look.accent);
    const cache = new Map<string, THREE.Material>();
    root.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      const old = mesh.material as THREE.MeshStandardMaterial;
      const c = (old.color?.clone() ?? new THREE.Color("#cccccc")).lerp(tint ? new THREE.Color(tint) : accent, tint ? 0.5 : 0.1);
      const id = `${c.getHexString()}:${old.map?.uuid ?? ""}:${old.vertexColors ? 1 : 0}`;
      if (!cache.has(id)) {
        // keep what carries the model's colours (a colour-map texture, vertex colours); emissive stays off for them
        const m = styledMaterial(c, style, { metal: (old.metalness ?? 0) > 0.5 }) as THREE.MeshStandardMaterial;
        if (old.map) { m.map = old.map; m.emissiveIntensity = 0; }
        if (old.vertexColors) { m.vertexColors = true; m.emissiveIntensity = 0; }
        cache.set(id, m);
      }
      mesh.material = cache.get(id)!;
    });
    return fitted;
  }, [scene, height, style, look, tint]);
  return <group {...group}><primitive object={object} /></group>;
}
