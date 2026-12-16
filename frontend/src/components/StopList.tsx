import type { CandidateStation, OptimizedStop, TripResponse } from "@/api/types";
import { formatGallons, formatUsd } from "@/lib/quantities";

export function StopList({
  trip,
  selectedStop,
  onSelectStop,
}: {
  trip: TripResponse;
  selectedStop: number | null;
  onSelectStop: (stopNumber: number) => void;
}) {
  const stops = trip.optimized_stops ?? [];
  const stations = new Map((trip.candidates?.stations ?? []).map((station) => [station.opis_id, station]));
  return (
    <section className="space-y-2" aria-label="Recommended stops">
      <h3 className="text-[11px] font-medium tracking-[0.14em] text-slate-600 uppercase dark:text-slate-300">Stops</h3>
      {stops.length === 0 ? (
        <p className="text-sm text-slate-600 dark:text-slate-300">No recommended purchases on this plan.</p>
      ) : (
        <ol className="space-y-2">
          {stops.map((stop) => (
            <li key={stop.stop_number}>
              <button
                type="button"
                aria-current={selectedStop === stop.stop_number ? "true" : undefined}
                onClick={() => onSelectStop(stop.stop_number)}
                className="flex w-full gap-3 rounded-lg border border-slate-200 bg-white p-2.5 text-left hover:border-teal-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-700 aria-[current=true]:border-teal-700 aria-[current=true]:bg-teal-50 dark:border-slate-700 dark:bg-slate-950 dark:aria-[current=true]:bg-teal-950/40"
              >
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-teal-700 text-xs font-semibold text-white">
                  {stop.stop_number}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{stopTitle(stop)}</span>
                  <span className="mt-0.5 block text-xs text-slate-600 dark:text-slate-300">
                    {formatGallons(stop.gallons_purchased)} · {formatUsd(stop.purchase_cost_usd)} ·{" "}
                    {formatGallons(stop.fuel_on_arrival_gallons)} → {formatGallons(stop.fuel_on_departure_gallons)}
                  </span>
                  <DetourNote station={stations.get(stop.station_id)} />
                </span>
              </button>
            </li>
          ))}
        </ol>
      )}
      <OtherStations trip={trip} />
    </section>
  );
}

function stopTitle(stop: OptimizedStop): string {
  return stop.station_name || stop.station_address || stop.station_id;
}

function DetourNote({ station }: { station: CandidateStation | undefined }) {
  if (!station) return null;
  return (
    <span className="mt-1 block text-xs text-slate-600 dark:text-slate-300">
      Estimated offset {Math.round(station.estimated_detour_m)} m
      {station.detour_verified ? "" : " — not a verified road"}
    </span>
  );
}

function OtherStations({ trip }: { trip: TripResponse }) {
  const selected = new Set((trip.optimized_stops ?? []).map((stop) => stop.station_id));
  const others = (trip.candidates?.stations ?? []).filter((station) => !selected.has(station.opis_id));
  if (others.length === 0) return null;
  return (
    <details className="rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700">
      <summary className="cursor-pointer text-slate-700 dark:text-slate-200">
        Other corridor stations ({others.length})
      </summary>
      <ul className="mt-2 max-h-48 space-y-2 overflow-auto">
        {others.map((station) => (
          <li key={station.opis_id} className="text-xs text-slate-600 dark:text-slate-300">
            <span className="font-medium text-slate-800 dark:text-slate-100">{station.name}</span>
            {" · "}
            {station.city}, {station.state}
            {" · "}
            {formatUsd(station.median_price_usd_per_gallon)}/gal
            {" · "}
            offset {Math.round(station.estimated_detour_m)} m
            {station.detour_verified ? "" : " (not a road)"}
          </li>
        ))}
      </ul>
    </details>
  );
}
