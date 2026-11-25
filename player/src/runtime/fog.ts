// Environments set their own fog (a corridor wants it close, a cliff must see the horizon); restored on unmount.
import { useThree } from "@react-three/fiber";
import { useEffect } from "react";
import * as THREE from "three";

export function useSceneFog(color: THREE.ColorRepresentation, near: number, far: number) {
  const scene = useThree((s) => s.scene);
  useEffect(() => {
    const previous = scene.fog;
    scene.fog = new THREE.Fog(color, near, far);
    return () => { scene.fog = previous; };
  }, [scene, color, near, far]);
}
