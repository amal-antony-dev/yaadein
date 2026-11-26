// kit:fx/fireflies@1: small warm lights blinking and wandering slowly in the dark, around wherever the camera looks.
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { particleScale, rng, softDot, wrapAroundView, type FxProps } from "@yaadein/runtime";

const COUNT = { low: 40, medium: 80, high: 140 } as const;
const BOX: [number, number, number] = [10, 4, 10];

const vertex = /* glsl */ `
  attribute float phase;
  uniform float time;
  uniform float scale;
  varying float glow;
  void main() {
    // each one pulses on its own rhythm: mostly dim, a short bright blink
    float b = 0.5 + 0.5 * sin(time * (0.8 + fract(phase * 7.0)) + phase * 6.283);
    glow = pow(b, 6.0);
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    gl_PointSize = scale * (0.35 + glow) * (8.0 / -mv.z);
    gl_Position = projectionMatrix * mv;
  }`;
const fragment = /* glsl */ `
  uniform sampler2D map;
  uniform vec3 color;
  varying float glow;
  void main() {
    float a = texture2D(map, gl_PointCoord).a;
    gl_FragColor = vec4(color * (0.6 + glow), a * (0.25 + 0.75 * glow));
  }`;

export default function Fireflies({ params, quality, seed }: FxProps<{ density?: keyof typeof COUNT }>) {
  const count = Math.round(COUNT[params.density ?? "low"] * particleScale[quality]);
  const points = useRef<THREE.Points>(null);
  const { positions, phases, wander } = useMemo(() => {
    const r = rng(`${seed}:fireflies`);
    const positions = new Float32Array(count * 3), phases = new Float32Array(count), wander = new Float32Array(count);
    for (let i = 0; i < count; i++) {
      positions.set([(r() - 0.5) * BOX[0], (r() - 0.5) * BOX[1], (r() - 0.5) * BOX[2]], i * 3);
      phases[i] = r(); wander[i] = r() * 6.283;
    }
    return { positions, phases, wander };
  }, [seed, count]);
  const uniforms = useMemo(() => ({ time: { value: 0 }, scale: { value: quality === "low" ? 14 : 18 }, map: { value: softDot() },
                                    color: { value: new THREE.Color("#ffe27a") } }), [quality]);
  useFrame(({ camera, clock }, dt) => {
    uniforms.time.value = clock.elapsedTime;
    const pos = points.current?.geometry.attributes.position as THREE.BufferAttribute | undefined;
    if (!pos) return;
    const t = clock.elapsedTime;
    for (let i = 0; i < count; i++) {
      const w = wander[i];
      pos.setXYZ(i, pos.getX(i) + Math.sin(t * 0.5 + w) * dt * 0.15, pos.getY(i) + Math.sin(t * 0.7 + w * 2) * dt * 0.08,
                 pos.getZ(i) + Math.cos(t * 0.45 + w) * dt * 0.15);
    }
    wrapAroundView(pos, camera, BOX, 4);
    pos.needsUpdate = true;
  });
  return (
    <points ref={points} frustumCulled={false}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
        <bufferAttribute attach="attributes-phase" args={[phases, 1]} />
      </bufferGeometry>
      <shaderMaterial vertexShader={vertex} fragmentShader={fragment} uniforms={uniforms} transparent depthWrite={false}
                      blending={THREE.AdditiveBlending} />
    </points>
  );
}
