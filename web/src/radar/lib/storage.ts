/** Preference keys moved from the `firndb:` prefix to `tropopoint:`. Reads the new key,
 *  and on first miss carries an old value across once so a returning browser keeps its
 *  settings. Every storage call is guarded: private windows can throw. */
export function readPref(storage: Storage | undefined, key: string): string | null {
  if (!storage) return null;
  try {
    const value = storage.getItem(key);
    if (value != null) return value;
    const legacyKey = key.replace(/^tropopoint:/, "firndb:");
    const legacy = storage.getItem(legacyKey);
    if (legacy != null) { storage.setItem(key, legacy); storage.removeItem(legacyKey); }
    return legacy;
  } catch { return null; }
}

export function writePref(storage: Storage | undefined, key: string, value: string): void {
  try { storage?.setItem(key, value); } catch { /* unavailable storage: applies to this session only */ }
}
