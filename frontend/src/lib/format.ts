// The seeded scenario uses a fixed epoch far in the past; render times as
// UTC clock strings, and deadlines as relative durations.

export function clock(t: number): string {
  return new Date(t * 1000).toISOString().replace("T", " ").slice(0, 19) + "Z";
}

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "--";
  const s = Math.round(seconds);
  if (Math.abs(s) < 90) return `${s}s`;
  const m = Math.round(s / 60);
  if (Math.abs(m) < 90) return `${m}m`;
  const h = s / 3600;
  return `${h.toFixed(1)}h`;
}

export function actionLabel(action: string): string {
  return action.replace(/_/g, " ");
}

export function pct(x: number): string {
  return `${(x * 100).toFixed(0)}%`;
}

export function db(x: number): string {
  return `${x >= 0 ? "+" : ""}${x.toFixed(1)} dB`;
}
