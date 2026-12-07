/** The `next` query value, only if it is a same-origin path (starts with one `/`, never `//`
 *  or `/\`). Anything else falls back to `/`, which prevents an open redirect after login. */
export function safeNext(value: string | null | undefined): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) return "/";
  if (/[\u0000-\u001f\u007f]/.test(value)) return "/";
  return value;
}
