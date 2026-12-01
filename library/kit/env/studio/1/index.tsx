// kit:env/studio@1: the Author's test studio (never in gifts: status draft, so the Matcher and Director never see
// it). A floor, a back wall and a low plinth, evenly lit, so a new component is seen clearly. "frame" sets how far
// the framed view (plinth.view) stands back: small things close, large things further away.
// Origin: floor centre; the camera looks along -z.
import { Anchor, StyledMaterial, type EnvProps } from "@yaadein/runtime";

type Params = { frame?: "small" | "medium" | "large" };
const TOP = 0.5;                                                      // the plinth's top
const VIEW = { small: [0, TOP + 0.45, 1.1], medium: [0, TOP + 0.8, 2.0], large: [0, TOP + 1.3, 3.6] } as const;

export default function Studio({ params }: EnvProps<Params>) {
  const view = VIEW[params.frame ?? "small"];
  return (
    <group>
      <mesh rotation-x={-Math.PI / 2}><planeGeometry args={[14, 14]} /><StyledMaterial role="floor" /></mesh>
      <mesh position={[0, 3, -4]}><planeGeometry args={[14, 6]} /><StyledMaterial role="wall" /></mesh>
      <mesh position={[0, TOP / 2, 0]}><boxGeometry args={[1.3, TOP, 1.3]} /><StyledMaterial role="base" /></mesh>
      <hemisphereLight args={["#ffffff", "#666677", 1.4]} />
      <directionalLight position={[2, 4, 3]} intensity={1.6} />
      <directionalLight position={[-3, 2, 1]} intensity={0.6} />

      <Anchor name="studio_start" position={[0, TOP + 1.6, view[2] + 2.5]} />
      <Anchor name="plinth" position={[0, TOP + 0.15, 0]} />
      <Anchor name="plinth.top" position={[0, TOP, 0]} />
      <Anchor name="plinth.view" position={[view[0], view[1], view[2]]} />
    </group>
  );
}
