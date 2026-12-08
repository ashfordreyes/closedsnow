import { useCallback, useSyncExternalStore } from "react";

/** The phone layout's breakpoint; matches the `max-[680px]:` variants in the markup. */
export const PHONE = "(max-width: 680px)";

/** Whether a media query matches, re-rendering when it starts or stops matching. */
export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback((onChange: () => void) => {
    const list = window.matchMedia(query);
    list.addEventListener("change", onChange);
    return () => list.removeEventListener("change", onChange);
  }, [query]);
  return useSyncExternalStore(subscribe, () => window.matchMedia(query).matches);
}
