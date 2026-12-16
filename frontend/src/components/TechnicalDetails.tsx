import type { TripResponse } from "@/api/types";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";

export function TechnicalDetails({ trip }: { trip: TripResponse }) {
  const calls = trip.metadata?.external_calls;
  const timings = trip.metadata?.timings_ms ?? {};
  const timingEntries = Object.entries(timings);
  return (
    <Collapsible className="rounded-lg border border-slate-200 dark:border-slate-700">
      <CollapsibleTrigger className="flex w-full items-center justify-between px-3 py-2 text-left text-sm font-medium">
        Technical details
        <span className="text-xs font-normal text-slate-600 dark:text-slate-300">Calls, timings, coverage</span>
      </CollapsibleTrigger>
      <CollapsibleContent className="space-y-3 border-t border-slate-200 px-3 py-3 text-xs text-slate-600 dark:border-slate-700 dark:text-slate-300">
        <dl className="grid grid-cols-2 gap-2">
          <Item label="Provider HTTP attempts" value={calls?.http_attempts ?? "not reported"} />
          <Item label="Estimated provider credits" value={calls?.estimated_credits ?? "not reported"} />
          <Item label="Provider time" value={calls?.provider_ms != null ? `${calls.provider_ms} ms` : "not reported"} />
          <Item label="Cache time" value={calls?.cache_ms != null ? `${calls.cache_ms} ms` : "not reported"} />
          <Item label="Eligible candidates" value={trip.metadata?.coverage?.eligible_candidates ?? "not reported"} />
          <Item label="Unresolved in corridor" value={trip.metadata?.coverage?.unresolved_in_corridor ?? "not reported"} />
          <Item label="Dataset hash prefix" value={trip.metadata?.dataset_source_hash_prefix ?? "not reported"} />
          <Item label="Matcher" value={trip.metadata?.station_matcher_version ?? "not reported"} />
        </dl>
        <div>
          <p className="font-medium text-slate-800 dark:text-slate-100">Attempts by API</p>
          <CountList record={calls?.attempts_by_api} empty="No provider attempts were reported." />
        </div>
        <div>
          <p className="font-medium text-slate-800 dark:text-slate-100">Cache hits by API</p>
          <CountList record={calls?.cache_hits_by_api} empty="No cache hits were reported." />
        </div>
        <div>
          <p className="font-medium text-slate-800 dark:text-slate-100">Backend timings</p>
          {timingEntries.length === 0 ? (
            <p>No timings were returned.</p>
          ) : (
            <ul className="mt-1 space-y-0.5">
              {timingEntries.map(([key, value]) => (
                <li key={key} className="flex justify-between gap-3 tabular-nums">
                  <span>{key}</span>
                  <span>{value} ms</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <p>
          Map tiles are separate requests to OpenFreeMap and are not included in these provider counts. The routing API key stays on the server.
        </p>
        {trip.plan && (
          <p>
            This result is cached for {trip.plan.ttl_seconds} seconds under an opaque id. It is not a permanent trip record. Opening the map link reads the cache and does not recompute the route.
          </p>
        )}
      </CollapsibleContent>
    </Collapsible>
  );
}

function Item({ label, value }: { label: string; value: string | number }) {
  return (
    <div>
      <dt className="text-slate-600 dark:text-slate-300">{label}</dt>
      <dd className="font-medium text-slate-800 tabular-nums dark:text-slate-100">{value}</dd>
    </div>
  );
}

function CountList({ record, empty }: { record: Record<string, number> | undefined; empty: string }) {
  const entries = Object.entries(record ?? {});
  if (entries.length === 0) return <p>{empty}</p>;
  return (
    <ul className="mt-1 space-y-0.5 tabular-nums">
      {entries.map(([key, value]) => (
        <li key={key} className="flex justify-between gap-3">
          <span>{key}</span>
          <span>{value}</span>
        </li>
      ))}
    </ul>
  );
}
