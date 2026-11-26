// kit:music/soft_piano_1@1: Satie's Gymnopédie No. 1, solo piano (public domain; see assets.json). Loops.
import { MusicTrack, type MusicProps } from "@yaadein/runtime";

const src = new URL("./audio/gymnopedie_1.mp3", import.meta.url).href;

export default function SoftPiano1(props: MusicProps) {
  return <MusicTrack src={src} {...props} />;
}
