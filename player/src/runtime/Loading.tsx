// While the first scene's code and models load (and, for a published gift, while its photos are fetched after the
// lock): three soft dots in the gift's accent colour on its background, instead of an empty screen.
export function Loading({ color, background }: { color?: string; background?: string }) {
  return (
    <div className="loading" data-testid="loading" style={{ background, ["--dot" as any]: color ?? "#f4efe6" }}
         role="status" aria-label="Opening your gift">
      <span /><span /><span />
    </div>
  );
}
