// kit:prop/photo_frame@1: a standing picture frame with one of the sender's photos (params.photo), propped on an
// easel back. "reveal" uncovers the photo (a paper cover slides up and fades, the photo brightens); "glow" warms
// the frame with a soft pulse of light. Turns to face the camera. Hand-built. Origin = the anchor it stands on; +y up; faces +z.
// Footprint 0.22 x 0.14. The photo keeps its own shape (landscape or portrait) inside a frame sized to fit.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { StyledMaterial, softDot, usePhoto, type PropProps, useFaceCamera } from "@yaadein/runtime";

const FRAME = { wood: "#7a4e2d", gold: "#c9a24a", white: "#f1ede4" } as const;
const MAX_W = 0.19, MAX_H = 0.2, BORDER = 0.018, LEAN = -0.17;

type Params = { photo: string; frame?: keyof typeof FRAME; hidden_until_reveal?: boolean };

export default function PhotoFrame({ params, animation, highlighted }: PropProps<Params>) {
  const face = useRef<THREE.Group>(null);
  useFaceCamera(face);                     // a photo is never seen edge-on
  const { texture, aspect } = usePhoto(params.photo);
  const w = aspect >= MAX_W / MAX_H ? MAX_W : MAX_H * aspect;
  const h = w / aspect;
  const hidden = !!params.hidden_until_reveal;
  const photo = useRef<THREE.MeshBasicMaterial>(null);
  const cover = useRef<THREE.Mesh>(null);
  const halo = useRef<THREE.Mesh>(null);
  const light = useRef<THREE.PointLight>(null);
  const reveal = useRef<{ key: number; t: number } | null>(null);
  const glow = useRef<{ key: number; t: number } | null>(null);

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;
    if (animation?.name === "reveal" && reveal.current?.key !== animation.key) reveal.current = { key: animation.key, t: now };
    if (animation?.name === "glow" && glow.current?.key !== animation.key) glow.current = { key: animation.key, t: now };
    const r = reveal.current ? smooth(Math.min(1, (now - reveal.current.t) / 1.6)) : 0;
    const shown = hidden ? r : 1;
    const g = glow.current ? smooth(Math.min(1, (now - glow.current.t) / 1.2)) : reveal.current ? 0.5 * r : 0;
    const breathe = highlighted && !reveal.current && !glow.current ? 0.5 + 0.5 * Math.sin(now * 3) : 0;
    if (photo.current) photo.current.color.setScalar(0.25 + 0.7 * shown + 0.08 * g);
    if (cover.current) {
      cover.current.visible = hidden && r < 1;
      cover.current.position.y = h * 1.05 * r;
      (cover.current.material as THREE.MeshStandardMaterial).opacity = 1 - r;
    }
    if (halo.current) (halo.current.material as THREE.MeshBasicMaterial).opacity = 0.55 * g + 0.25 * breathe + (g ? 0.1 * Math.sin(now * 2) : 0);
    if (light.current) light.current.intensity = 0.9 * g + 0.3 * breathe;
  });

  const fw = w + BORDER * 2, fh = h + BORDER * 2, frameColor = FRAME[params.frame ?? "wood"];
  return (
    <group ref={face} position={[0, 0.006, 0]}>
      <group rotation-x={LEAN} position={[0, fh / 2 * Math.cos(LEAN), 0]}>
        {/* frame and backing */}
        <mesh position={[0, 0, -0.008]}>
          <boxGeometry args={[fw, fh, 0.014]} />
          <meshStandardMaterial color={frameColor} roughness={params.frame === "gold" ? 0.35 : 0.8}
                                metalness={params.frame === "gold" ? 0.6 : 0} />
        </mesh>
        {/* the photo (unlit, so its colours stay true in any light) */}
        <mesh position={[0, 0, 0.0005]}>
          <planeGeometry args={[w, h]} />
          <meshBasicMaterial key={texture ? texture.uuid : "blank"} ref={photo} map={texture} color={texture ? "#ffffff" : "#d9d2c5"} toneMapped={false} />
        </mesh>
        {/* glass sheen */}
        <mesh position={[0, 0, 0.002]}>
          <planeGeometry args={[w, h]} />
          <meshBasicMaterial color="#ffffff" transparent opacity={0.05} depthWrite={false} />
        </mesh>
        {/* the cover that slides off on "reveal" */}
        <group position={[0, 0, 0.003]}>
          <mesh ref={cover} visible={hidden}>
            <planeGeometry args={[w, h]} />
            <meshStandardMaterial color="#efe6d4" transparent roughness={1} />
          </mesh>
        </group>
        {/* a soft halo behind the frame for "glow" */}
        <mesh ref={halo} position={[0, 0, -0.02]}>
          <planeGeometry args={[fw * 2.2, fh * 2.2]} />
          <meshBasicMaterial map={softDot()} color="#ffd9a0" transparent opacity={0} depthWrite={false} toneMapped={false} />
        </mesh>
        <pointLight ref={light} position={[0, 0, 0.12]} color="#ffd9a0" intensity={0} distance={0.6} decay={2} />
      </group>
      {/* the easel leg behind */}
      <mesh position={[0, fh * 0.4, -0.06]} rotation-x={0.35}>
        <boxGeometry args={[0.02, fh * 0.85, 0.008]} />
        <StyledMaterial role="wood" />
      </mesh>
    </group>
  );
}

const smooth = (t: number) => t * t * (3 - 2 * t);
