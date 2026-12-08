import { legendHeading, legendPanel } from "../../ui";
import type { ProductInfo } from "../lib/api";

/** Driven by the palette the tiles were actually rendered with, so switching to velocity
 *  cannot leave a dBZ scale sitting over m/s data. */
export default function ProductLegend({ product }: { product?: ProductInfo }) {
  const colors = product?.colors ?? [];
  const columns = `repeat(${Math.max(colors.length, 1)}, 1fr)`;
  const lastBreak = Math.max((product?.breaks.length ?? 0) - 1, 0);
  const labelStride = colors.length > 8 ? Math.ceil((lastBreak + 1) / 6) : 1;
  return (
    <aside className={legendPanel} aria-label={`${product?.label ?? "Product"} scale`}>
      <div className={legendHeading}><span>{product?.label ?? "Product"}</span><span>{product?.unit}</span></div>
      <div className="grid h-3 overflow-hidden rounded-xs" style={{ gridTemplateColumns: columns }} aria-hidden="true">
        {colors.map((rgb, index) => <i key={index} style={{ background: `rgb(${rgb.join(",")})` }} />)}
      </div>
      {/* Dense super-resolution palettes keep every color step, but label at most a useful
          handful of boundaries so the scale stays legible in the narrow overlay rail. */}
      <div className="mt-1 grid font-mono text-2xs text-storm-text-muted" style={{ gridTemplateColumns: columns }} aria-hidden="true">
        {colors.map((_, index) => (
          <span key={index} className="translate-x-1/2 text-right">
            {index <= lastBreak && (index % labelStride === 0 || index === lastBreak) ? product?.breaks[index] : ""}
          </span>
        ))}
      </div>
    </aside>
  );
}
