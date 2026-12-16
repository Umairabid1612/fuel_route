import type { OptimizeRequest, TripResponse } from "@/api/types";
import { corridorInRange, TANK_GALLONS, CORRIDOR_MIN_MILES, CORRIDOR_MAX_MILES } from "@/lib/quantities";

export interface PlannerInput {
  start: string;
  finish: string;
  gallons: number;
  reserve: number;
  corridorMiles: number;
  price: string;
}

export function parseEndpoint(raw: string): string | { lat: number; lon: number } | null {
  const text = raw.trim();
  if (!text) return null;
  const match = text.match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/);
  if (!match) return text;
  const lat = Number(match[1]);
  const lon = Number(match[2]);
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return null;
  return { lat, lon };
}

export function validatePlanner(input: PlannerInput): string | null {
  if (!parseEndpoint(input.start)) return "Enter a starting location.";
  if (!parseEndpoint(input.finish)) return "Enter a destination.";
  if (input.gallons < 0 || input.gallons > TANK_GALLONS) {
    return "Starting fuel must be between 0 and 50 gallons.";
  }
  if (input.reserve < 0 || input.reserve > TANK_GALLONS) {
    return "Reserve must be between 0 and 50 gallons.";
  }
  if (input.gallons + input.reserve > TANK_GALLONS + 1e-9) {
    return "Starting fuel plus reserve cannot exceed 50 gallons.";
  }
  if (!corridorInRange(input.corridorMiles)) {
    return `Corridor must be between ${CORRIDOR_MIN_MILES.toFixed(5)} and ${CORRIDOR_MAX_MILES} miles.`;
  }
  const price = input.price.trim();
  if (price) {
    const amount = Number(price);
    if (!Number.isFinite(amount) || amount <= 0) {
      return "Starting fuel price must be a positive number of USD per gallon.";
    }
  }
  return null;
}

export function buildOptimizeRequest(input: PlannerInput): OptimizeRequest {
  const start = parseEndpoint(input.start);
  const finish = parseEndpoint(input.finish);
  if (start == null || finish == null) {
    throw new Error("validatePlanner should run before buildOptimizeRequest");
  }
  const body: OptimizeRequest = {
    start,
    finish,
    initial_fuel_gallons: input.gallons,
    reserve: input.reserve,
    corridor_miles: input.corridorMiles,
  };
  const price = input.price.trim();
  if (price) body.initial_fuel_price_per_gallon = price;
  return body;
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isTripResponse(value: unknown): value is TripResponse {
  if (!isRecord(value) || !isRecord(value.route)) return false;
  const geometry = value.route.geometry;
  if (!isRecord(geometry)) return false;
  return geometry.type === "LineString" || geometry.type === "MultiLineString";
}

export function redactSecrets(value: unknown): unknown {
  if (typeof value === "string") return value.replace(/apiKey=[^&\s"']+/gi, "apiKey=[REDACTED]");
  if (Array.isArray(value)) return value.map(redactSecrets);
  if (!isRecord(value)) return value;
  const out: Record<string, unknown> = {};
  for (const [key, item] of Object.entries(value)) {
    out[key] = /api[_-]?key|secret|password|authorization/i.test(key)
      ? "[REDACTED]"
      : redactSecrets(item);
  }
  return out;
}

const FAILURE_TITLES: Record<number, string> = {
  400: "Check the trip inputs",
  422: "This trip cannot be planned",
  500: "The server failed while planning this trip",
  502: "Routing provider returned an unusable response",
  503: "Routing provider is unavailable",
  504: "Routing provider timed out",
};

export function describeFailure(status: number, payload: unknown): { title: string; message: string } {
  const title = FAILURE_TITLES[status] ?? `Request failed (${status || "network"})`;
  if (!isRecord(payload) || !isRecord(payload.error)) {
    return {
      title,
      message: status
        ? "The server did not return a FuelRoute error body."
        : "The request did not reach the API.",
    };
  }
  const message = typeof payload.error.message === "string" ? payload.error.message : title;
  return { title, message };
}

export const EXAMPLES = [
  {
    id: "dallas-austin",
    label: "Dallas → Austin",
    start: "Dallas, TX",
    finish: "Austin, TX",
  },
  {
    id: "chicago-dallas",
    label: "Chicago → Dallas",
    start: "Chicago, IL",
    finish: "Dallas, TX",
  },
  {
    id: "ny-la",
    label: "New York → Los Angeles",
    start: "New York, NY",
    finish: "Los Angeles, CA",
  },
] as const;
