// kit:prop/railing@1: A simple wooden balcony railing with vertical balusters and a smooth top rail.
// Built by an Author (author_attempts 36, judge 5/5), approved into the kit by the curator.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, type PropProps } from "@yaadein/runtime";

export default function WoodenBalconyRailing({ highlighted }: PropProps) {
  const groupRef = useRef<THREE.Group>(null);

  useFrame(({ clock }) => {
    if (groupRef.current) {
      const t = clock.elapsedTime;
      const bob = highlighted ? Math.sin(t * 4) * 0.02 : 0;
      groupRef.current.position.y = bob;
    }
  });

  const length = 1.2;
  const height = 0.9;
  const postWidth = 0.08;
  const balustersCount = 7;

  return (
    <group ref={groupRef}>
      {/* Left Post */}
      <mesh position={[-length / 2 + postWidth / 2, height / 2, 0]}>
        <boxGeometry args={[postWidth, height, postWidth]} />
        <StyledMaterial role="wood" />
      </mesh>
      {/* Right Post */}
      <mesh position={[length / 2 - postWidth / 2, height / 2, 0]}>
        <boxGeometry args={[postWidth, height, postWidth]} />
        <StyledMaterial role="wood" />
      </mesh>
      {/* Top Rail */}
      <mesh position={[0, height - 0.04, 0]}>
        <boxGeometry args={[length, 0.08, 0.12]} />
        <StyledMaterial role="wood" />
      </mesh>
      {/* Bottom Rail */}
      <mesh position={[0, 0.08, 0]}>
        <boxGeometry args={[length, 0.06, 0.1]} />
        <StyledMaterial role="wood" />
      </mesh>
      {/* Balusters */}
      {Array.from({ length: balustersCount }).map((_, i) => {
        const x = -length / 2 + postWidth + (i + 0.5) * ((length - postWidth * 2) / balustersCount);
        return (
          <mesh key={i} position={[x, height / 2, 0]}>
            <boxGeometry args={[0.03, height - 0.16, 0.03]} />
            <StyledMaterial role="wood" />
          </mesh>
        );
      })}
    </group>
  );
}