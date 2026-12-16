import { useState } from "react";
import type { TripResponse } from "@/api/types";
import { formatDuration, formatGallons, formatMiles, formatMilesFromMeters, formatUsd } from "@/lib/quantities";
import { redactSecrets } from "@/lib/trip";

export function TripSummary({ trip, requestJson }: { trip: TripResponse; requestJson: string | null }) {
  const plan = trip.fuel_plan;
  const comparison = trip.comparison;
  return (
    <section className="space-y-3" aria-label="Trip summary">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-[11px] font-medium tracking-[0.14em] text-slate-600 uppercase dark:text-slate-300">Trip</h2>
        <button
          type="button"
          className="text-xs font-medium text-blue-800 underline-offset-2 hover:underline dark:text-blue-300"
          onClick={() => downloadTrip(trip)}
        >
          Download JSON
        </button>
      </div>
      {trip.feasible === false && trip.error && (
        <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-950 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-100">
          <p className="font-medium">Infeasible fuel plan</p>
          <p>{trip.error.message}</p>
          {plan?.reachable_mi && <p>Reachable distance reported: {formatMiles(plan.reachable_mi)}.</p>}
          {plan?.blocked_at_mi && <p>Blocked at {formatMiles(plan.blocked_at_mi)} along the route.</p>}
          <p className="mt-1 text-xs">The road geometry is still shown when the API returned it.</p>
        </div>
      )}
      <div className="grid grid-cols-2 gap-2">
        <div className="rounded-lg bg-slate-900 px-3 py-2 text-white dark:bg-slate-100 dark:text-slate-900">
          <p className="text-[11px] text-slate-300 dark:text-slate-600">Purchase cost</p>
          <p className="text-xl font-semibold tabular-nums">{formatUsd(plan?.total_purchase_expenditure_usd)}</p>
        </div>
        <div className="rounded-lg border border-teal-700/40 bg-teal-50 px-3 py-2 dark:border-teal-800 dark:bg-teal-950/40">
          <p className="text-[11px] text-teal-900 dark:text-teal-100">Comparable savings</p>
          <p className="text-xl font-semibold tabular-nums text-teal-950 dark:text-teal-50">
            {comparison?.comparable_savings_usd ? formatUsd(comparison.comparable_savings_usd) : "Not reported"}
          </p>
        </div>
      </div>
      <dl className="grid grid-cols-3 gap-2 text-center">
        <Mini label="Distance" value={formatMilesFromMeters(trip.route.distance_m)} />
        <Mini label="Duration" value={formatDuration(trip.route.duration_s)} />
        <Mini label="Stops" value={String(trip.optimized_stops?.length ?? 0)} />
      </dl>
      <details className="rounded-lg border border-slate-200 dark:border-slate-700">
        <summary className="cursor-pointer px-3 py-2 text-sm font-medium">Fuel accounting</summary>
        <dl className="grid grid-cols-2 gap-2 px-3 pb-3">
          {plan?.starting_fuel_gallons != null && <Stat label="Starting fuel" value={formatGallons(plan.starting_fuel_gallons)} />}
          {plan?.fuel_purchased_gallons != null && <Stat label="Fuel purchased" value={formatGallons(plan.fuel_purchased_gallons)} />}
          {plan?.fuel_consumed_gallons != null && <Stat label="Fuel consumed" value={formatGallons(plan.fuel_consumed_gallons)} />}
          {plan?.remaining_fuel_gallons != null && <Stat label="Fuel remaining" value={formatGallons(plan.remaining_fuel_gallons)} />}
          {plan?.detour_miles != null && <Stat label="Estimated detour" value={formatMiles(plan.detour_miles)} />}
          {plan?.driving_miles != null && <Stat label="Model driving miles" value={formatMiles(plan.driving_miles)} />}
          <Stat
            label="Estimated baseline cost"
            value={comparison?.baseline_purchase_expenditure_usd ? formatUsd(comparison.baseline_purchase_expenditure_usd) : "Unavailable"}
          />
          {plan?.initial_fuel_consumed_cost_usd != null && (
            <Stat label="Starting fuel consumed, valued" value={formatUsd(plan.initial_fuel_consumed_cost_usd)} hint="Only because a starting price was sent." />
          )}
          {plan?.estimated_total_fuel_consumed_value_usd != null && (
            <Stat label="Estimated value of fuel consumed" value={formatUsd(plan.estimated_total_fuel_consumed_value_usd)} />
          )}
        </dl>
        {comparison?.savings_note && <p className="px-3 pb-3 text-[11px] text-slate-600 dark:text-slate-300">{comparison.savings_note}</p>}
      </details>
      {trip.route.endpoint_snapping?.significant_snap && (
        <p className="text-xs text-amber-800 dark:text-amber-200">
          An endpoint snapped {Math.round(trip.route.endpoint_snapping.start_snap_m ?? 0)} m /{" "}
          {Math.round(trip.route.endpoint_snapping.finish_snap_m ?? 0)} m onto the road network.
        </p>
      )}
      {trip.route.reconciliation_warning && (
        <p className="text-xs text-amber-800 dark:text-amber-200">{trip.route.reconciliation_warning}</p>
      )}
      {trip.metadata?.limitations && trip.metadata.limitations.length > 0 && (
        <ul className="space-y-1 rounded-lg bg-slate-100 px-3 py-2 text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-200">
          {trip.metadata.limitations.map((item) => (
            <li key={item}>{item}</li>
          ))}
          {trip.metadata.detour_verification_status && (
            <li>Detour status: {trip.metadata.detour_verification_status}</li>
          )}
        </ul>
      )}
      {(trip.metadata?.coverage?.unresolved_in_corridor ?? 0) > 0 && (
        <p className="text-xs text-slate-600 dark:text-slate-300">
          {trip.metadata?.coverage?.unresolved_in_corridor} station IDs in the corridor had no accepted coordinates and were excluded.
        </p>
      )}
      {trip.map_url && <MapLink url={trip.map_url} />}
      {requestJson && (
        <details className="text-xs text-slate-600 dark:text-slate-300">
          <summary className="cursor-pointer">Request sent</summary>
          <pre className="mt-2 overflow-auto rounded-md bg-slate-100 p-2 text-[11px] text-slate-800 dark:bg-slate-950 dark:text-slate-200">
            {requestJson}
          </pre>
        </details>
      )}
    </section>
  );
}

function Mini({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md bg-slate-100 px-2 py-1.5 dark:bg-slate-800">
      <dt className="text-[11px] text-slate-600 dark:text-slate-300">{label}</dt>
      <dd className="text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-50">{value}</dd>
    </div>
  );
}

function MapLink({ url }: { url: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="flex flex-wrap gap-2">
      <button
        type="button"
        className="rounded-md border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-100 dark:hover:bg-slate-800"
        onClick={() => {
          void navigator.clipboard.writeText(url).then(() => {
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1500);
          });
        }}
      >
        {copied ? "Copied" : "Copy map link"}
      </button>
      <a
        href={url}
        className="rounded-md bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-white dark:bg-slate-100 dark:text-slate-900"
      >
        Open map
      </a>
      <p className="w-full text-[11px] text-slate-600 dark:text-slate-300">Private link. Expires in 30 minutes and does not recompute the route.</p>
    </div>
  );
}
function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-md bg-slate-50 px-2 py-1.5 dark:bg-slate-950">
      <dt className="text-[11px] text-slate-600 dark:text-slate-300">{label}</dt>
      <dd className="text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-50">{value}</dd>
      {hint && <p className="mt-0.5 text-[11px] leading-snug text-slate-600 dark:text-slate-300">{hint}</p>}
    </div>
  );
}

function downloadTrip(trip: TripResponse) {
  const blob = new Blob([JSON.stringify(redactSecrets(trip), null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "fuelroute-trip.json";
  link.click();
  URL.revokeObjectURL(url);
}
