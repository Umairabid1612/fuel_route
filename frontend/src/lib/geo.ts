import type { CandidateStation, TripResponse } from "@/api/types";
import { priceBand, sortPrices, type PriceBand } from "@/lib/priceBands";

export type LngLat = [number, number];

export interface LineGeometry {
  type: string;
  coordinates: unknown;
}

export function lineCoordinates(geometry: LineGeometry | undefined): LngLat[] {
  if (!geometry) return [];
  if (geometry.type === "LineString" && Array.isArray(geometry.coordinates)) {
    return geometry.coordinates.filter(isLngLat);
  }
  if (geometry.type === "MultiLineString" && Array.isArray(geometry.coordinates)) {
    return geometry.coordinates.flatMap((part) => (Array.isArray(part) ? part.filter(isLngLat) : []));
  }
  return [];
}

function isLngLat(value: unknown): value is LngLat {
  return (
    Array.isArray(value) &&
    value.length >= 2 &&
    typeof value[0] === "number" &&
    typeof value[1] === "number" &&
    Number.isFinite(value[0]) &&
    Number.isFinite(value[1])
  );
}

export function boundsOf(coords: LngLat[]): [LngLat, LngLat] | null {
  let minLon = Infinity;
  let minLat = Infinity;
  let maxLon = -Infinity;
  let maxLat = -Infinity;
  for (const [lon, lat] of coords) {
    minLon = Math.min(minLon, lon);
    minLat = Math.min(minLat, lat);
    maxLon = Math.max(maxLon, lon);
    maxLat = Math.max(maxLat, lat);
  }
  if (!Number.isFinite(minLon)) return null;
  return [
    [minLon, minLat],
    [maxLon, maxLat],
  ];
}

export function nearestVertex(coords: LngLat[], lon: number, lat: number): LngLat | null {
  if (coords.length === 0) return null;
  const step = Math.max(1, Math.ceil(coords.length / 3000));
  let bestIndex = 0;
  let best = Number.POSITIVE_INFINITY;
  const score = (index: number) => {
    const [x, y] = coords[index]!;
    const dx = x - lon;
    const dy = y - lat;
    return dx * dx + dy * dy;
  };
  for (let index = 0; index < coords.length; index += step) {
    const next = score(index);
    if (next < best) {
      best = next;
      bestIndex = index;
    }
  }
  const start = Math.max(0, bestIndex - step);
  const end = Math.min(coords.length - 1, bestIndex + step);
  for (let index = start; index <= end; index += 1) {
    const next = score(index);
    if (next < best) {
      best = next;
      bestIndex = index;
    }
  }
  return coords[bestIndex] ?? null;
}

export interface CandidateFeatureProperties {
  name: string;
  place: string;
  address: string;
  price: string;
  band: PriceBand;
  detour_m: string;
  detour_verified: string;
  match_method: string;
  location_source: string;
  observations: string;
  ambiguous: string;
}

export function candidateFeatures(trip: TripResponse, enabled: Record<PriceBand, boolean>) {
  const stations = trip.candidates?.stations ?? [];
  const selected = new Set((trip.optimized_stops ?? []).map((stop) => stop.station_id));
  const prices = sortPrices(
    stations.map((station) => Number(station.median_price_usd_per_gallon)),
  );
  const features = stations
    .filter((station) => !selected.has(station.opis_id))
    .map((station) => featureFor(station, prices))
    .filter((feature) => enabled[feature.properties.band]);
  return { type: "FeatureCollection" as const, features };
}

function featureFor(station: CandidateStation, prices: number[]) {
  const price = Number(station.median_price_usd_per_gallon);
  return {
    type: "Feature" as const,
    geometry: {
      type: "Point" as const,
      coordinates: [station.coordinates.lon, station.coordinates.lat] as LngLat,
    },
    properties: {
      name: station.name,
      place: `${station.city}, ${station.state}`,
      address: station.address,
      price: Number.isFinite(price) ? price.toFixed(2) : station.median_price_usd_per_gallon,
      band: priceBand(price, prices),
      detour_m: String(station.estimated_detour_m),
      detour_verified: station.detour_verified ? "yes" : "no",
      match_method: station.match_method,
      location_source: station.location_source,
      observations: String(station.price_observation_count),
      ambiguous: station.price_ambiguous ? "yes" : "no",
    } satisfies CandidateFeatureProperties,
  };
}

export function routeFeature(trip: TripResponse) {
  return {
    type: "FeatureCollection" as const,
    features: [
      {
        type: "Feature" as const,
        properties: {},
        geometry: trip.route.geometry,
      },
    ],
  };
}

export function offsetFeatures(trip: TripResponse) {
  const route = lineCoordinates(trip.route.geometry);
  const features = [];
  for (const stop of trip.optimized_stops ?? []) {
    if (!stop.coordinates) continue;
    const near = nearestVertex(route, stop.coordinates.lon, stop.coordinates.lat);
    if (!near) continue;
    features.push({
      type: "Feature" as const,
      properties: { stop: stop.stop_number, estimated: true },
      geometry: {
        type: "LineString" as const,
        coordinates: [
          [stop.coordinates.lon, stop.coordinates.lat],
          near,
        ],
      },
    });
  }
  return { type: "FeatureCollection" as const, features };
}

export function tripBounds(trip: TripResponse): [LngLat, LngLat] | null {
  const coords = lineCoordinates(trip.route.geometry);
  if (trip.start) coords.push([trip.start.lon, trip.start.lat]);
  if (trip.finish) coords.push([trip.finish.lon, trip.finish.lat]);
  for (const stop of trip.optimized_stops ?? []) {
    if (stop.coordinates) coords.push([stop.coordinates.lon, stop.coordinates.lat]);
  }
  return boundsOf(coords);
}
