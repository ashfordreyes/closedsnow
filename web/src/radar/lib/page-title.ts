import { useEffect } from "react";

/** Client views know their site and product only after loading, so they refine the static
 *  metadata title: `<view> – <site> <product> | ClosedSnow` (digital.gov page-title standard). */
export function usePageTitle(view: string, detail?: string | null): void {
  useEffect(() => {
    document.title = `${view}${detail ? ` – ${detail}` : ""} | ClosedSnow`;
  }, [view, detail]);
}
