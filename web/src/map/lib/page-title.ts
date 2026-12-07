import { useEffect } from "react";

/** The view knows its site and product only after loading: `Storm Watch – <site> <product> · ClosedSnow`. */
export function usePageTitle(detail?: string | null): void {
  useEffect(() => {
    document.title = `Storm Watch${detail ? ` – ${detail}` : ""} · ClosedSnow`;
  }, [detail]);
}
