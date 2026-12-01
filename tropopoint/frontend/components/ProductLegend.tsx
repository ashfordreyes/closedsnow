import type { ProductInfo } from "../lib/api";

/** Driven by the palette the tiles were actually rendered with, so switching to velocity
 *  cannot leave a dBZ scale sitting over m/s data. Shared by the 2D and 3D consoles so the
 *  legend can never disagree with either. */
export default function ProductLegend({ product }: { product?: ProductInfo }) {
  const colors = product?.colors ?? [];
  const columns = `repeat(${Math.max(colors.length, 1)}, 1fr)`;
  const lastBreak = Math.max((product?.breaks.length ?? 0) - 1, 0);
  const labelStride = colors.length > 8 ? Math.ceil((lastBreak + 1) / 6) : 1;
  return (
    <aside className="reflectivity-legend" aria-label={`${product?.label ?? "Product"} scale`}>
      <div className="legend-heading"><span>{product?.label ?? "Product"}</span><span>{product?.unit}</span></div>
      <div className="legend-scale" style={{ gridTemplateColumns: columns }} aria-hidden="true">
        {colors.map((rgb, index) => <i key={index} style={{ background: `rgb(${rgb.join(",")})` }} />)}
      </div>
      {/* Dense super-resolution palettes keep every color step, but label at most a useful
          handful of boundaries so the scale stays legible in the narrow overlay rail. */}
      <div className="legend-values" style={{ gridTemplateColumns: columns }} aria-hidden="true">
        {colors.map((_, index) => (
          <span key={index}>
            {index <= lastBreak && (index % labelStride === 0 || index === lastBreak) ? product?.breaks[index] : ""}
          </span>
        ))}
      </div>
    </aside>
  );
}
