/** Every storage call is guarded: private windows can throw. */
export function readPref(storage: Storage | undefined, key: string): string | null {
  if (!storage) return null;
  try { return storage.getItem(key); } catch { return null; }
}

export function writePref(storage: Storage | undefined, key: string, value: string): void {
  try { storage?.setItem(key, value); } catch { /* unavailable storage: applies to this session only */ }
}
