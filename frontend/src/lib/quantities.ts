export const TANK_GALLONS = 50;
export const MILES_PER_GALLON = 10;
export const METERS_PER_MILE = 1609.344;
export const CORRIDOR_MIN_M = 100;
export const CORRIDOR_MAX_M = 8046.72;
export const CORRIDOR_MIN_MILES = CORRIDOR_MIN_M / METERS_PER_MILE;
export const CORRIDOR_MAX_MILES = CORRIDOR_MAX_M / METERS_PER_MILE;

export function parseQuantity(value: string | number | null | undefined): number {
  if (typeof value === "number") return value;
  if (typeof value !== "string") return Number.NaN;
  const text = value.trim();
  const slash = text.indexOf("/");
  if (slash > 0) {
    const numerator = Number(text.slice(0, slash));
    const denominator = Number(text.slice(slash + 1));
    if (!Number.isFinite(numerator) || !Number.isFinite(denominator) || denominator === 0) {
      return Number.NaN;
    }
    return numerator / denominator;
  }
  return Number(text);
}

export function clampGallons(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(TANK_GALLONS, Math.max(0, Math.round(value * 10) / 10));
}

export function formatGallons(value: string | number | null | undefined): string {
  const amount = parseQuantity(value);
  if (!Number.isFinite(amount)) return "—";
  return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(amount)} gal`;
}

export function formatUsd(value: string | number | null | undefined): string {
  if (value == null || value === "") return "—";
  const amount = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(amount)) return String(value);
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(amount);
}

export function formatMiles(value: string | number | null | undefined): string {
  const miles = parseQuantity(value);
  if (!Number.isFinite(miles)) return "—";
  return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 }).format(miles)} mi`;
}

export function formatMilesFromMeters(meters: number | null | undefined): string {
  if (meters == null || !Number.isFinite(meters)) return "—";
  return formatMiles(meters / METERS_PER_MILE);
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return "—";
  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.round((total % 3600) / 60);
  if (hours <= 0) return `${minutes} min`;
  return `${hours} h ${minutes} min`;
}

export function corridorMeters(miles: number): number {
  return miles * METERS_PER_MILE;
}

export function corridorInRange(miles: number): boolean {
  if (!Number.isFinite(miles)) return false;
  const meters = corridorMeters(miles);
  return meters >= CORRIDOR_MIN_M - 1e-6 && meters <= CORRIDOR_MAX_M + 1e-6;
}
