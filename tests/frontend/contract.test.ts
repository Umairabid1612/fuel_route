import { describe, expect, it } from "vitest";
import { parseQuantity, corridorInRange, formatGallons, CORRIDOR_MIN_MILES } from "@/lib/quantities";
import { buildOptimizeRequest, describeFailure, isTripResponse, validatePlanner } from "@/lib/trip";
import { fuelProfile } from "@/lib/fuelProfile";
import { priceBand, sortPrices } from "@/lib/priceBands";
import success from "../fixtures/frontend/success.json";
import infeasible from "../fixtures/frontend/infeasible.json";
import type { TripResponse } from "@/api/types";

const trip = success as TripResponse;
const blocked = infeasible as TripResponse;

describe("quantities", () => {
  it("parses whole numbers and rational strings from the API", () => {
    expect(parseQuantity("26")).toBe(26);
    expect(parseQuantity("13/2")).toBe(6.5);
    expect(parseQuantity("21/10")).toBeCloseTo(2.1);
  });

  it("formats gallon rationals for display", () => {
    expect(formatGallons("13/2")).toBe("6.5 gal");
  });

  it("accepts the documented corridor bounds", () => {
    expect(corridorInRange(1)).toBe(true);
    expect(corridorInRange(5)).toBe(true);
    expect(corridorInRange(CORRIDOR_MIN_MILES)).toBe(true);
    expect(corridorInRange(0.062)).toBe(false);
    expect(corridorInRange(6)).toBe(false);
  });
});

describe("optimize request", () => {
  const base = {
    start: "Dallas, TX",
    finish: "Austin, TX",
    gallons: 12.5,
    reserve: 0,
    corridorMiles: 1,
    price: "",
  };

  it("omits a blank starting price and sends coordinates when both numbers are typed", () => {
    expect(validatePlanner(base)).toBeNull();
    expect(buildOptimizeRequest(base)).toEqual({
      start: "Dallas, TX",
      finish: "Austin, TX",
      initial_fuel_gallons: 12.5,
      reserve: 0,
      corridor_miles: 1,
    });
    expect(buildOptimizeRequest({ ...base, start: "32.7767, -96.797", finish: "30.2672, -97.7431" })).toMatchObject({
      start: { lat: 32.7767, lon: -96.797 },
      finish: { lat: 30.2672, lon: -97.7431 },
    });
  });

  it("sends the starting price as a decimal string", () => {
    expect(buildOptimizeRequest({ ...base, price: "3.50" }).initial_fuel_price_per_gallon).toBe("3.50");
  });

  it("rejects fuel plus reserve above the tank", () => {
    expect(validatePlanner({ ...base, gallons: 40, reserve: 20 })).toMatch(/cannot exceed 50/);
  });
});

describe("trip payloads", () => {
  it("recognizes a route body and ignores a validation error", () => {
    expect(isTripResponse(trip)).toBe(true);
    expect(isTripResponse(blocked)).toBe(true);
    expect(isTripResponse({ error: { code: "invalid_parameter", message: "no" } })).toBe(false);
  });

  it("derives the fuel profile from arrival and departure gallons", () => {
    const points = fuelProfile(trip);
    expect(points.map((point) => point.label)).toEqual([
      "Start",
      "Stop 1 arrival",
      "Stop 1 departure",
      "Destination",
    ]);
    expect(points[1]?.gallons).toBe(38);
    expect(points[2]?.gallons).toBe(50);
    expect(points[2]?.mile).toBe(points[1]?.mile);
    expect(points.at(-1)).toMatchObject({ mile: 200, gallons: 42 });
    expect(fuelProfile(blocked)).toEqual([]);
  });

  it("bands candidate prices within the returned set", () => {
    const prices = sortPrices([4.1, 3, 3.4]);
    expect(priceBand(3, prices)).toBe("low");
    expect(priceBand(3.4, prices)).toBe("mid");
    expect(priceBand(4.1, prices)).toBe("high");
  });
});

describe("API failures", () => {
  it.each([
    [400, "Check the trip inputs"],
    [422, "This trip cannot be planned"],
    [502, "Routing provider returned an unusable response"],
    [503, "Routing provider is unavailable"],
    [504, "Routing provider timed out"],
  ])("maps HTTP %s", (status, title) => {
    expect(describeFailure(status, { error: { message: "from the server" } })).toEqual({
      title,
      message: "from the server",
    });
  });
});
