// kit:fx/petals@1: petals drifting down and turning gently, around wherever the camera looks.
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { particleScale, rng, type FxProps } from "@yaadein/runtime";

const COUNT = { low: 30, medium: 60, high: 110 } as const;
const COLOUR = { jasmine: "#fffaf0", rose: "#e0475e", sakura: "#ffc0d3", generic: "#ffd6e0" } as const;
const BOX = new THREE.Vector3(6, 4, 6);

type Params = { kind?: keyof typeof COLOUR; density?: keyof typeof COUNT };

export default function Petals({ params, quality, seed }: FxProps<Params>) {
  const count = Math.round(COUNT[params.density ?? "low"] * particleScale[quality]);
  const color = COLOUR[params.kind ?? "generic"];
  const mesh = useRef<THREE.InstancedMesh>(null);
  const geometry = useMemo(() => {
    // a petal: a small rounded teardrop, slightly cupped
    const shape = new THREE.Shape();
    shape.moveTo(0, -0.5);
    shape.quadraticCurveTo(0.55, -0.1, 0, 0.5);
    shape.quadraticCurveTo(-0.55, -0.1, 0, -0.5);
    const g = new THREE.ShapeGeometry(shape, 4);
    g.scale(0.035, params.kind === "jasmine" ? 0.05 : 0.04, 1);
    return g;
  }, [params.kind]);
  const petals = useMemo(() => {
    const r = rng(`${seed}:petals`);
    return Array.from({ length: count }, () => ({
      p: new THREE.Vector3((r() - 0.5) * BOX.x, r() * BOX.y, (r() - 0.5) * BOX.z),
      spin: new THREE.Vector3(r() * 2, r() * 2, r() * 2), fall: 0.18 + r() * 0.15, sway: r() * 6.283,
    }));
  }, [seed, count]);
  const m = useMemo(() => new THREE.Matrix4(), []), q = useMemo(() => new THREE.Quaternion(), []), e = useMemo(() => new THREE.Euler(), []);
  const one = useMemo(() => new THREE.Vector3(1, 1, 1), []), centre = useMemo(() => new THREE.Vector3(), []);

  useFrame(({ camera, clock }, dt) => {
    if (!mesh.current) return;
    const t = clock.elapsedTime;
    camera.getWorldDirection(centre).multiplyScalar(2.5).add(camera.position);
    petals.forEach((x, i) => {
      x.p.y -= x.fall * dt;
      x.p.x += Math.sin(t * 0.9 + x.sway) * dt * 0.12;
      for (const k of ["x", "y", "z"] as const) {      // wrap around a box in front of the camera
        const size = BOX[k], lo = centre[k] - size / 2;
        x.p[k] = lo + ((((x.p[k] - lo) % size) + size) % size);
      }
      e.set(t * x.spin.x, t * x.spin.y, t * x.spin.z);
      mesh.current!.setMatrixAt(i, m.compose(x.p, q.setFromEuler(e), one));
    });
    mesh.current.instanceMatrix.needsUpdate = true;
  });
  return (
    <instancedMesh ref={mesh} args={[geometry, undefined, count]} frustumCulled={false}>
      <meshStandardMaterial color={color} side={THREE.DoubleSide} roughness={0.9} emissive={color} emissiveIntensity={0.15} />
    </instancedMesh>
  );
}
