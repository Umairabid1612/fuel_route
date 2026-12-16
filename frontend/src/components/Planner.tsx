/** Plan / Results panel: starting fuel gauge, presets, and optimize request builder. */
import { ArrowLeftRight, ChevronDown, PanelLeftClose } from "lucide-react";
import { useEffect, useState } from "react";
import type { OptimizeRequest, TripResponse } from "@/api/types";
import { FuelChart } from "@/components/FuelChart";
import { FuelGauge } from "@/components/FuelGauge";
import { StopList } from "@/components/StopList";
import { TechnicalDetails } from "@/components/TechnicalDetails";
import { TripSummary } from "@/components/TripSummary";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { CORRIDOR_MAX_MILES, CORRIDOR_MIN_MILES, TANK_GALLONS } from "@/lib/quantities";
import { buildOptimizeRequest, EXAMPLES, validatePlanner } from "@/lib/trip";

export function Planner({
  busy,
  error,
  trip,
  requestJson,
  selectedStop,
  onSelectStop,
  onSubmit,
  onCancel,
  onClose,
  onCollapse,
}: {
  busy: boolean;
  error: { title: string; message: string } | null;
  trip: TripResponse | null;
  requestJson: string | null;
  selectedStop: number | null;
  onSelectStop: (stopNumber: number) => void;
  onSubmit: (body: OptimizeRequest) => void;
  onCancel: () => void;
  onClose: () => void;
  onCollapse: () => void;
}) {
  const [start, setStart] = useState("Dallas, TX");
  const [finish, setFinish] = useState("Austin, TX");
  const [gallons, setGallons] = useState(TANK_GALLONS);
  const [reserve, setReserve] = useState(0);
  const [corridorMiles, setCorridorMiles] = useState(1);
  const [price, setPrice] = useState("");
  const [advanced, setAdvanced] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [tab, setTab] = useState<"plan" | "results">("plan");

  useEffect(() => {
    if (trip) setTab("results");
  }, [trip]);

  useEffect(() => {
    if (error) setTab("plan");
  }, [error]);

  function submit() {
    const input = { start, finish, gallons, reserve, corridorMiles, price };
    const message = validatePlanner(input);
    setFormError(message);
    if (message) return;
    onSubmit(buildOptimizeRequest(input));
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      <div className="flex items-center gap-2 border-b border-slate-200 px-2 py-2 dark:border-slate-800">
        <div className="flex min-w-0 flex-1 rounded-md bg-slate-100 p-0.5 dark:bg-slate-800" role="tablist" aria-label="Planner">
          <TabButton selected={tab === "plan"} onClick={() => setTab("plan")}>
            Plan
          </TabButton>
          <TabButton selected={tab === "results"} onClick={() => setTab("results")} disabled={!trip && !busy}>
            Results
          </TabButton>
        </div>
        <Button type="button" variant="ghost" size="icon" className="hidden lg:inline-flex" aria-label="Collapse panel" onClick={onCollapse}>
          <PanelLeftClose size={16} />
        </Button>
        <Button type="button" variant="ghost" size="sm" className="lg:hidden" onClick={onClose}>
          Close
        </Button>
      </div>

      {tab === "plan" ? (
        <form
          aria-label="Trip planner"
          className="flex min-h-0 flex-1 flex-col"
          onSubmit={(event) => {
            event.preventDefault();
            if (!busy) submit();
          }}
        >
          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 py-3">
            <div className="rounded-lg border border-slate-200 dark:border-slate-700">
              <label className="block px-3 pt-2 text-[11px] font-medium tracking-wide text-slate-600 uppercase dark:text-slate-300" htmlFor="start-location">
                Starting location
              </label>
              <Input id="start-location" value={start} onChange={(event) => setStart(event.target.value)} placeholder="Address or lat, lon" autoComplete="off" className="border-0 shadow-none focus-visible:outline-none" />
              <div className="flex items-center gap-2 border-y border-slate-200 px-2 py-1 dark:border-slate-700">
                <span className="h-px flex-1 bg-slate-200 dark:bg-slate-700" />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  aria-label="Swap locations"
                  onClick={() => {
                    setStart(finish);
                    setFinish(start);
                  }}
                >
                  <ArrowLeftRight size={14} />
                </Button>
                <span className="h-px flex-1 bg-slate-200 dark:bg-slate-700" />
              </div>
              <label className="block px-3 pt-2 text-[11px] font-medium tracking-wide text-slate-600 uppercase dark:text-slate-300" htmlFor="finish-location">
                Destination
              </label>
              <Input id="finish-location" value={finish} onChange={(event) => setFinish(event.target.value)} placeholder="Address or lat, lon" autoComplete="off" className="border-0 shadow-none focus-visible:outline-none" />
            </div>

            <FuelGauge gallons={gallons} onChange={setGallons} />

            <Collapsible open={advanced} onOpenChange={setAdvanced}>
              <CollapsibleTrigger className="flex w-full items-center justify-between text-sm font-medium text-slate-800 dark:text-slate-100">
                Advanced settings
                <ChevronDown size={16} className={advanced ? "rotate-180" : ""} />
              </CollapsibleTrigger>
              <CollapsibleContent className="space-y-3 pt-3">
                <label className="block text-sm text-slate-800 dark:text-slate-100" htmlFor="fuel-price">
                  Starting fuel price (USD/gal)
                  <span className="mt-1 block text-xs font-normal text-slate-600 dark:text-slate-300">
                    Optional. Blank means the response will not value fuel already in the tank.
                  </span>
                </label>
                <Input id="fuel-price" inputMode="decimal" value={price} onChange={(event) => setPrice(event.target.value)} placeholder="3.50" />
                <label className="block text-sm text-slate-800 dark:text-slate-100" htmlFor="reserve">
                  Reserve (gallons)
                </label>
                <Input id="reserve" type="number" min={0} max={50} step={0.1} value={reserve} onChange={(event) => setReserve(Number(event.target.value))} />
                <label className="block text-sm text-slate-800 dark:text-slate-100" htmlFor="corridor">
                  Corridor (miles)
                  <span className="mt-1 block text-xs font-normal text-slate-600 dark:text-slate-300">
                    {CORRIDOR_MIN_MILES.toFixed(5)} to {CORRIDOR_MAX_MILES} miles. Default 1.
                  </span>
                </label>
                <Input
                  id="corridor"
                  type="number"
                  min={CORRIDOR_MIN_MILES}
                  max={CORRIDOR_MAX_MILES}
                  step={0.1}
                  value={corridorMiles}
                  onChange={(event) => setCorridorMiles(Number(event.target.value))}
                />
              </CollapsibleContent>
            </Collapsible>

            <label className="block text-sm font-medium text-slate-800 dark:text-slate-100" htmlFor="example-route">
              Example route
            </label>
            <select
              id="example-route"
              className="h-9 w-full rounded-md border border-slate-300 bg-white px-2 text-sm text-slate-900 dark:border-slate-600 dark:bg-slate-950 dark:text-slate-100"
              defaultValue=""
              onChange={(event) => {
                const example = EXAMPLES.find((item) => item.id === event.target.value);
                if (!example) return;
                setStart(example.start);
                setFinish(example.finish);
              }}
            >
              <option value="">Choose an example</option>
              {EXAMPLES.map((example) => (
                <option key={example.id} value={example.id}>
                  {example.label}
                </option>
              ))}
            </select>
            <p className="text-xs text-slate-600 dark:text-slate-300">
              Examples fill the form only. Address trips can use up to three provider calls. A lat, lon pair uses one.
            </p>
          </div>
          <div className="space-y-2 border-t border-slate-200 px-3 py-3 dark:border-slate-800">
            {formError && (
              <p role="alert" className="text-sm text-red-800 dark:text-red-200">
                {formError}
              </p>
            )}
            {error && (
              <div role="alert" className="rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-950 dark:border-red-800 dark:bg-red-950/50 dark:text-red-50">
                <p className="font-medium">{error.title}</p>
                <p>{error.message}</p>
              </div>
            )}
            {busy && (
              <p role="status" className="text-sm text-slate-700 dark:text-slate-200">
                Planning route…
              </p>
            )}
            <div className="flex gap-2">
              <Button type="submit" className="flex-1" disabled={busy}>
                {busy ? "Planning route…" : "Optimize route"}
              </Button>
              {busy && (
                <Button type="button" variant="outline" onClick={onCancel}>
                  Cancel
                </Button>
              )}
            </div>
          </div>
        </form>
      ) : (
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 py-3">
          <button type="button" className="text-xs font-medium text-blue-800 underline dark:text-blue-300" onClick={() => setTab("plan")}>
            Back to plan
          </button>
          {trip ? (
            <>
              <TripSummary trip={trip} requestJson={requestJson} />
              <FuelChart trip={trip} />
              <StopList trip={trip} selectedStop={selectedStop} onSelectStop={onSelectStop} />
              <TechnicalDetails trip={trip} />
            </>
          ) : (
            <p className="text-sm text-slate-700 dark:text-slate-200">Optimize a route to see cost, stops, and the fuel profile.</p>
          )}
        </div>
      )}
    </div>
  );
}

function TabButton({
  selected,
  disabled,
  onClick,
  children,
}: {
  selected: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: string;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={selected}
      disabled={disabled}
      className={
        selected
          ? "h-8 flex-1 rounded bg-white text-sm font-medium text-slate-900 shadow-sm dark:bg-slate-950 dark:text-slate-50"
          : "h-8 flex-1 rounded text-sm font-medium text-slate-600 disabled:opacity-40 dark:text-slate-300"
      }
      onClick={onClick}
    >
      {children}
    </button>
  );
}
