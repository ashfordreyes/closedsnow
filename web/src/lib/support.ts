// Pay-what-you-want amounts: $0, or $3 to $20 in whole dollars (docs/web-design.md).
// The API must re-check these bounds; the slider is not a trust boundary.

export const MIN_PAID_USD = 3;
export const MAX_USD = 20;
/** Slider positions: 0 is $0, then one per dollar from MIN_PAID_USD to MAX_USD. */
export const LAST_POSITION = MAX_USD - MIN_PAID_USD + 1;

export function amountAt(position: number): number {
  const p = Math.min(Math.max(Math.round(position), 0), LAST_POSITION);
  return p === 0 ? 0 : p + MIN_PAID_USD - 1;
}

export function positionOf(amountUsd: number): number {
  if (amountUsd < MIN_PAID_USD) return 0;
  return Math.min(amountUsd, MAX_USD) - MIN_PAID_USD + 1;
}

export type Frequency = "one_time" | "monthly" | "yearly";

export const FREQUENCIES: { value: Frequency; label: string; suffix: string }[] = [
  { value: "one_time", label: "One time", suffix: "" },
  { value: "monthly", label: "Monthly", suffix: " / month" },
  { value: "yearly", label: "Yearly", suffix: " / year" },
];
