// kit:fx/petals@2: petals drifting down and turning gently, around wherever the camera looks.
// @2: still seen on a phone. @1 scaled its count by the quality level like heavy effects do, which left about ten tiny
// petals in a big box on a phone: nearly invisible. Petals are one draw call of a few triangles each, so a phone keeps
// a floor of petals, a little larger, in a box fitted to what the camera sees: on a phone held upright the view is
// narrow, and @1's wide box put most of its petals out of sight.
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { particleScale, rng, type FxProps } from "@yaadein/runtime";

const COUNT = { low: 30, medium: 60, high: 110 } as const;
const AT_LEAST = { low: 60, medium: 100, high: 160 } as const;     // per density, on any device (one draw call)
const COLOUR = { jasmine: "#fff3d6", rose: "#e0475e", sakura: "#ffc0d3", generic: "#ffd6e0" } as const;
const AHEAD = 2.2, DEPTH = 2.8;            // the box: from 0.8 m to 3.6 m in front of the camera

type Params = { kind?: keyof typeof COLOUR; density?: keyof typeof COUNT };

export default function Petals({ params, quality, seed }: FxProps<Params>) {
  const density = params.density ?? "low";
  const count = Math.max(AT_LEAST[density], Math.round(COUNT[density] * particleScale[quality]));
  const size = quality === "high" ? 1.3 : 1.9;                      // small screens: larger petals, still a few pixels
  const color = COLOUR[params.kind ?? "generic"];
  const mesh = useRef<THREE.InstancedMesh>(null);
  const geometry = useMemo(() => {
    // a petal: a small rounded teardrop, slightly cupped
    const shape = new THREE.Shape();
    shape.moveTo(0, -0.5);
    shape.quadraticCurveTo(0.55, -0.1, 0, 0.5);
    shape.quadraticCurveTo(-0.55, -0.1, 0, -0.5);
    const g = new THREE.ShapeGeometry(shape, 4);
    g.scale(0.04 * size, (params.kind === "jasmine" ? 0.055 : 0.045) * size, 1);
    return g;
  }, [params.kind, size]);
  const petals = useMemo(() => {
    const r = rng(`${seed}:petals`);
    return Array.from({ length: count }, () => ({
      p: new THREE.Vector3((r() - 0.5) * 3, r() * 3, (r() - 0.5) * 3),
      spin: new THREE.Vector3(r() * 2, r() * 2, r() * 2), fall: 0.18 + r() * 0.15, sway: r() * 6.283,
    }));
  }, [seed, count]);
  const m = useMemo(() => new THREE.Matrix4(), []), q = useMemo(() => new THREE.Quaternion(), []), e = useMemo(() => new THREE.Euler(), []);
  const one = useMemo(() => new THREE.Vector3(1, 1, 1), []), centre = useMemo(() => new THREE.Vector3(), []);
  const box = useMemo(() => new THREE.Vector3(), []);

  useFrame(({ camera, clock }, dt) => {
    if (!mesh.current) return;
    const t = clock.elapsedTime;
    camera.getWorldDirection(centre).multiplyScalar(AHEAD).add(camera.position);
    const cam = camera as THREE.PerspectiveCamera;
    const h = 2 * AHEAD * Math.tan(THREE.MathUtils.degToRad((cam.fov ?? 50) / 2)) * 1.3;
    const w = Math.max(1.2, h * (cam.aspect ?? 1));
    box.set(Math.max(w, DEPTH), h, Math.max(w, DEPTH));     // square in x/z: the camera may face any way
    petals.forEach((x, i) => {
      x.p.y -= x.fall * dt;
      x.p.x += Math.sin(t * 0.9 + x.sway) * dt * 0.12;
      for (const k of ["x", "y", "z"] as const) {      // wrap around a box in front of the camera
        const size = box[k], lo = centre[k] - size / 2;
        x.p[k] = lo + ((((x.p[k] - lo) % size) + size) % size);
      }
      e.set(t * x.spin.x, t * x.spin.y, t * x.spin.z);
      mesh.current!.setMatrixAt(i, m.compose(x.p, q.setFromEuler(e), one));
    });
    mesh.current.instanceMatrix.needsUpdate = true;
  });
  return (
    <instancedMesh ref={mesh} args={[geometry, undefined, count]} frustumCulled={false}>
      <meshStandardMaterial color={color} side={THREE.DoubleSide} roughness={0.9} emissive={color} emissiveIntensity={0.08} />
    </instancedMesh>
  );
}
