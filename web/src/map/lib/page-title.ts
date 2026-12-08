import { useEffect } from "react";

/** The view knows its site and product only after loading: `ClosedSnow – <site> <product>`. */
export function usePageTitle(detail?: string | null): void {
  useEffect(() => {
    document.title = detail ? `ClosedSnow – ${detail}` : "ClosedSnow";
  }, [detail]);
}
