import { useEffect, useState } from "react";

/** Base path of the closedsnow API (api/, not built yet). */
export const API_BASE = "/v1";

export async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(path, { signal, headers: { Accept: "application/json" } });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return (await res.json()) as T;
}

export async function postJson<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return (await res.json()) as T;
}

type State<T> = { status: "loading" } | { status: "error"; error: Error } | { status: "ok"; data: T };

/** Load a JSON file once per path. */
export function useJson<T>(path: string): State<T> {
  const [state, setState] = useState<State<T>>({ status: "loading" });
  useEffect(() => {
    const ctrl = new AbortController();
    setState({ status: "loading" });
    getJson<T>(path, ctrl.signal).then(
      (data) => setState({ status: "ok", data }),
      (error: unknown) => {
        if (!ctrl.signal.aborted) setState({ status: "error", error: error as Error });
      },
    );
    return () => ctrl.abort();
  }, [path]);
  return state;
}
