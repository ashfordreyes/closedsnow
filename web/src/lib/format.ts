export function formatTime(iso: string, timeZone: string, opts: Intl.DateTimeFormatOptions): string {
  return new Intl.DateTimeFormat("en-US", { timeZone, ...opts }).format(new Date(iso));
}

export const dayHour = (iso: string, tz: string) =>
  formatTime(iso, tz, { weekday: "short", hour: "numeric" });

export const hourOnly = (iso: string, tz: string) => formatTime(iso, tz, { hour: "numeric" });

export const fullDateTime = (iso: string, tz: string) =>
  formatTime(iso, tz, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" });

export const degrees = (f: number) => `${Math.round(f)} °F`;
