// kit:prop/floating_photo@1: one of the sender's photos (params.photo) as a thin glowing card lying back on a surface.
// "rise" lifts it into the air over ~2.2 s, turning upright to face the viewer and growing to 1.6 times its size,
// with a halo of light (params.glow) and sparks drifting around it; then it floats gently. "reveal" brightens the
// card from pure light into the photo in place (for hidden_until_reveal; "rise" reveals it as it goes). It turns to
// face the camera. Hand-built. Origin = the anchor; +y up; faces +z.
// Footprint 0.2 x 0.16.
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { particleScale, softDot, usePhoto, useStyle, type PropProps, useFaceCamera } from "@yaadein/runtime";

const MAX = 0.17, RISE = 0.16, GROW = 1.6;   // stays inside a close camera framing of its anchor
const SPARKS = 24;

type Params = { photo: string; glow?: "warm" | "cool" | "accent"; hidden_until_reveal?: boolean };

export default function FloatingPhoto({ params, animation, highlighted, quality, seed }: PropProps<Params>) {
  const face = useRef<THREE.Group>(null);
  useFaceCamera(face);                     // a photo is never seen edge-on
  const { texture, aspect } = usePhoto(params.photo);
  const { look } = useStyle();
  const colour = params.glow === "cool" ? "#cfe4ff" : params.glow === "accent" ? look.accent : "#ffd59a";
  const w = aspect >= 1 ? MAX : MAX * aspect, h = w / aspect;
  const hidden = !!params.hidden_until_reveal;
  const card = useRef<THREE.Group>(null);
  const photo = useRef<THREE.MeshBasicMaterial>(null);
  const veil = useRef<THREE.MeshBasicMaterial>(null);
  const halo = useRef<THREE.Mesh>(null);
  const sparks = useRef<THREE.Points>(null);
  const light = useRef<THREE.PointLight>(null);
  const rise = useRef<{ key: number; t: number } | null>(null);
  const reveal = useRef<{ key: number; t: number } | null>(null);

  const count = Math.max(6, Math.round(SPARKS * particleScale[quality]));
  const spark = useMemo(() => {
    const g = new THREE.BufferGeometry(), pos = new Float32Array(count * 3), phase = new Float32Array(count);
    let s = [...seed].reduce((a, c) => a * 31 + c.charCodeAt(0), 7) >>> 0;
    const rnd = () => ((s = (s * 1664525 + 1013904223) >>> 0) / 2 ** 32);
    for (let i = 0; i < count; i++) phase[i] = rnd() * Math.PI * 2;
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    return { g, phase };
  }, [count, seed]);

  useFrame(({ clock }) => {
    const now = clock.elapsedTime;
    if (animation?.name === "rise" && rise.current?.key !== animation.key) rise.current = { key: animation.key, t: now };
    if (animation?.name === "reveal" && reveal.current?.key !== animation.key) reveal.current = { key: animation.key, t: now };
    const k = rise.current ? smooth(Math.min(1, (now - rise.current.t) / 2.2)) : 0;
    const r = reveal.current ? smooth(Math.min(1, (now - reveal.current.t) / 1.5)) : 0;
    const shown = hidden ? Math.max(r, k) : 1;   // rising reveals it too (one animation per tap)
    const breathe = highlighted && !rise.current ? 0.5 + 0.5 * Math.sin(now * 3) : 0;
    const bob = k * 0.02 * Math.sin(now * 1.3);
    if (card.current) {
      card.current.position.set(0, 0.012 + (h / 2) * k * GROW + RISE * k + bob, 0);
      card.current.rotation.set(-Math.PI / 2 * (1 - k) * 0.85, 0.08 * k * Math.sin(now * 0.7), 0);
      card.current.scale.setScalar(1 + (GROW - 1) * k);
    }
    // before the reveal the card is pure light; after it, the photo shows through
    if (veil.current) veil.current.opacity = 1 - shown;
    if (photo.current) photo.current.color.setScalar(0.9 + 0.15 * k);
    if (halo.current) (halo.current.material as THREE.MeshBasicMaterial).opacity = 0.1 + 0.35 * k + 0.15 * breathe;
    if (light.current) light.current.intensity = 0.3 + 1.1 * k + 0.5 * breathe;
    if (sparks.current) {
      sparks.current.visible = k > 0.05;
      const pos = spark.g.getAttribute("position") as THREE.BufferAttribute, c = card.current!.position;
      for (let i = 0; i < count; i++) {
        const a = spark.phase[i] + now * 0.4, rad = (w * GROW) * (0.75 + 0.25 * Math.sin(now + i));
        pos.setXYZ(i, Math.cos(a) * rad, c.y + Math.sin(a * 1.7 + i) * h * GROW * 0.7, Math.sin(a) * rad * 0.4 - 0.03);
      }
      pos.needsUpdate = true;
    }
  });

  return (
    <group ref={face}>
      <group ref={card}>
        <mesh position={[0, 0, -0.002]}>
          <boxGeometry args={[w + 0.012, h + 0.012, 0.003]} />
          <meshBasicMaterial color={colour} toneMapped={false} />
        </mesh>
        <mesh>
          <planeGeometry args={[w, h]} />
          <meshBasicMaterial key={texture ? texture.uuid : "blank"} ref={photo} map={texture} color="#ffffff" toneMapped={false} />
        </mesh>
        <mesh position={[0, 0, 0.001]}>
          <planeGeometry args={[w, h]} />
          <meshBasicMaterial ref={veil} color={colour} transparent opacity={hidden ? 1 : 0} depthWrite={false} toneMapped={false} />
        </mesh>
        <mesh ref={halo} position={[0, 0, -0.01]}>
          <planeGeometry args={[w * 2.4, h * 2.4]} />
          <meshBasicMaterial map={softDot()} color={colour} transparent opacity={0.1} depthWrite={false} toneMapped={false} />
        </mesh>
        <pointLight ref={light} position={[0, 0, 0.15]} color={colour} intensity={0.4} distance={0.8} decay={2} />
      </group>
      <points ref={sparks} geometry={spark.g} visible={false}>
        <pointsMaterial map={softDot()} color={colour} size={0.035} transparent depthWrite={false} toneMapped={false} />
      </points>
    </group>
  );
}

const smooth = (t: number) => t * t * (3 - 2 * t);
