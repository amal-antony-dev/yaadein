// kit:prop/polaroid@1: an instant-camera print of one of the sender's photos (params.photo), with its caption
// handwritten on the white border (params.show_caption), leaning back a little on a small stand. "reveal" develops
// it: milky white fading into the photo over ~2.5 s; "lift" raises it towards the viewer and holds it there.
// Turns to face the camera. Hand-built. Origin = the anchor it stands on; +y up; faces +z. Footprint 0.16 x 0.12.
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import * as THREE from "three";
import { HANDWRITTEN, usePrint, type PropProps, useFaceCamera } from "@yaadein/runtime";

const W = 0.12, LEAN = -0.3, TILT = { left: 0.09, right: -0.09, none: 0 } as const;

type Params = { photo: string; show_caption?: boolean; tilt?: keyof typeof TILT; hidden_until_reveal?: boolean };

export default function Polaroid({ params, animation, highlighted }: PropProps<Params>) {
  const face = useRef<THREE.Group>(null);
  useFaceCamera(face);                     // a photo is never seen edge-on
  const { print, aspect } = usePrint(params.photo, { caption: params.show_caption ?? true, font: HANDWRITTEN });
  const h = W / aspect;
  const hidden = !!params.hidden_until_reveal;
  const card = useRef<THREE.Group>(null);
  const milk = useRef<THREE.MeshBasicMaterial>(null);
  const stand = useRef<THREE.Mesh>(null);
  const reveal = useRef<{ key: number; t: number } | null>(null);
  const lift = useRef<{ key: number; t: number } | null>(null);

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;
    if (animation?.name === "reveal" && reveal.current?.key !== animation.key) reveal.current = { key: animation.key, t: now };
    if (animation?.name === "lift" && lift.current?.key !== animation.key) lift.current = { key: animation.key, t: now };
    const r = reveal.current ? smooth(Math.min(1, (now - reveal.current.t) / 2.5)) : 0;
    const l = lift.current ? smooth(Math.min(1, (now - lift.current.t) / 1.4)) : 0;
    if (milk.current) milk.current.opacity = hidden ? 0.92 * (1 - r) : 0;
    if (stand.current) stand.current.scale.setScalar(Math.max(0.001, 1 - l));   // the stand stays behind: let it go
    if (card.current) {
      const breathe = highlighted && !reveal.current && !lift.current ? 0.012 * Math.sin(now * 3) : 0;
      card.current.position.set(0, h / 2 + 0.01 + 0.12 * l + breathe + (l ? 0.006 * Math.sin(now * 1.6) : 0), 0.04 * l);
      card.current.rotation.set(LEAN * (1 - l), 0, TILT[params.tilt ?? "left"] * (1 - 0.6 * l));
      card.current.scale.setScalar(1 + 0.35 * l);
    }
  });

  return (
    <group ref={face}>
      <group ref={card} position={[0, h / 2 + 0.01, 0]}>
        <mesh position={[0, 0, -0.001]}>
          <boxGeometry args={[W, h, 0.002]} />
          <meshStandardMaterial color="#f3efe6" roughness={0.9} />
        </mesh>
        <mesh position={[0, 0, 0.0005]}>
          <planeGeometry args={[W, h]} />
          <meshBasicMaterial key={print ? print.uuid : "blank"} map={print} color={print ? "#ffffff" : "#e9e4da"} toneMapped={false} />
        </mesh>
        {/* the developing haze over the picture area */}
        <mesh position={[0, h / 2 - W * 0.5, 0.001]}>
          <planeGeometry args={[W * 0.89, W * 0.89]} />
          <meshBasicMaterial ref={milk} color="#e8ecef" transparent opacity={hidden ? 0.92 : 0} depthWrite={false} toneMapped={false} />
        </mesh>
      </group>
      {/* a small wedge stand behind it */}
      <mesh ref={stand} position={[0, 0.02, -0.03]} rotation-x={0.6}>
        <boxGeometry args={[W * 0.5, 0.045, 0.006]} />
        <meshStandardMaterial color="#5a4636" roughness={0.9} />
      </mesh>
    </group>
  );
}

const smooth = (t: number) => t * t * (3 - 2 * t);
