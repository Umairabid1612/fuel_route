/** Reconstruct fuel-on-board vs driving miles from API stops (not a second optimizer). */
import type { TripResponse } from "@/api/types";
import { parseQuantity } from "@/lib/quantities";

export interface FuelPoint {
  mile: number;
  gallons: number;
  label: string;
}

export function fuelProfile(trip: TripResponse): FuelPoint[] {
  const plan = trip.fuel_plan;
  if (!trip.feasible || !plan || plan.feasible === false) return [];
  if (
    plan.starting_fuel_gallons == null ||
    plan.driving_miles == null ||
    plan.remaining_fuel_gallons == null
  ) {
    return [];
  }
  const points: FuelPoint[] = [];
  const start = parseQuantity(plan.starting_fuel_gallons);
  points.push({ mile: 0, gallons: start, label: "Start" });
  let mile = 0;
  for (const stop of trip.optimized_stops ?? []) {
    mile += parseQuantity(stop.driving_miles_from_previous);
    const arrival = parseQuantity(stop.fuel_on_arrival_gallons);
    const departure = parseQuantity(stop.fuel_on_departure_gallons);
    points.push({ mile, gallons: arrival, label: `Stop ${stop.stop_number} arrival` });
    if (Number.isFinite(departure) && departure !== arrival) {
      points.push({ mile, gallons: departure, label: `Stop ${stop.stop_number} departure` });
    }
  }
  const end = parseQuantity(plan.driving_miles);
  const remaining = parseQuantity(plan.remaining_fuel_gallons);
  const last = points[points.length - 1];
  if (!last || Math.abs(end - last.mile) > 1e-4 || Math.abs(remaining - last.gallons) > 1e-4) {
    points.push({ mile: end, gallons: remaining, label: "Destination" });
  }
  return points.filter((point) => Number.isFinite(point.mile) && Number.isFinite(point.gallons));
}
