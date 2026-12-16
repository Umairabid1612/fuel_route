/**
 * Root shell: same-origin API calls, stale-request guards, and /plan/<token> deep links.
 * Each optimize uses AbortController + monotonic seq so slower responses cannot overwrite
 * a newer trip. Shared plans load from GET /api/v1/routes/plans/<token>/ (cache only).
 */
import { Moon, PanelLeftOpen, Route, Sun } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { OptimizeRequest, TripResponse } from "@/api/types";
import { getSharedPlan, postOptimize } from "@/api/client";
import { ImportDialog } from "@/components/ImportDialog";
import { MapCanvas } from "@/components/MapCanvas";
import { Planner } from "@/components/Planner";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { describeFailure, isTripResponse } from "@/lib/trip";

type Failure = { title: string; message: string };

export function App() {
  const { theme, toggle } = useTheme();
  const [path, setPath] = useState(() => window.location.pathname);
  const [panelOpen, setPanelOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [trip, setTrip] = useState<TripResponse | null>(null);
  const [error, setError] = useState<Failure | null>(null);
  const [requestJson, setRequestJson] = useState<string | null>(null);
  const [selectedStop, setSelectedStop] = useState<number | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const seqRef = useRef(0);
  const token = tokenFromPath(path);

  useEffect(() => {
    const onPop = () => setPath(window.location.pathname);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    abortRef.current?.abort();
    abortRef.current = controller;
    const seq = ++seqRef.current;
    setBusy(true);
    setError(null);
    void getSharedPlan(token, controller.signal)
      .then((result) => {
        if (seq !== seqRef.current) return;
        if (isTripResponse(result.payload)) {
          setTrip(result.payload);
          setRequestJson(null);
          setSelectedStop(null);
          setError(null);
        } else {
          setTrip(null);
          setError(describeFailure(result.status, result.payload));
        }
      })
      .catch((reason: unknown) => {
        if (reason instanceof DOMException && reason.name === "AbortError") return;
        if (seq !== seqRef.current) return;
        setError({ title: "The request did not finish", message: "The cached trip could not be loaded." });
      })
      .finally(() => {
        if (seq === seqRef.current) setBusy(false);
      });
    return () => controller.abort();
  }, [token]);

  function leavePlanPath() {
    if (window.location.pathname === "/") return;
    window.history.pushState({}, "", "/");
    setPath("/");
  }

  function submit(body: OptimizeRequest) {
    if (busy) return;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const seq = ++seqRef.current;
    setBusy(true);
    setError(null);
    leavePlanPath();
    void postOptimize(body, controller.signal)
      .then((result) => {
        if (seq !== seqRef.current) return;
        setRequestJson(JSON.stringify(body, null, 2));
        if (isTripResponse(result.payload)) {
          setTrip(result.payload);
          setSelectedStop(null);
          setError(null);
        } else {
          setTrip(null);
          setError(describeFailure(result.status, result.payload));
        }
      })
      .catch((reason: unknown) => {
        if (reason instanceof DOMException && reason.name === "AbortError") return;
        if (seq !== seqRef.current) return;
        setError({ title: "The request did not finish", message: "The API could not be reached." });
      })
      .finally(() => {
        if (seq === seqRef.current) setBusy(false);
      });
  }

  function cancel() {
    abortRef.current?.abort();
    seqRef.current += 1;
    setBusy(false);
  }

  function importJson(text: string): string | null {
    let parsed: unknown;
    try {
      parsed = JSON.parse(text) as unknown;
    } catch {
      return "That text is not JSON.";
    }
    if (!isTripResponse(parsed)) return "This JSON has no route geometry from an optimize response.";
    cancel();
    setTrip(parsed);
    setError(null);
    setRequestJson(null);
    setSelectedStop(null);
    leavePlanPath();
    return null;
  }

  return (
    <div className="flex h-full max-h-full flex-col overflow-hidden bg-slate-100 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-slate-200 bg-white px-3 sm:px-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex min-w-0 items-center gap-3">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-slate-900 text-teal-300 dark:bg-slate-100 dark:text-teal-800">
            <Route size={18} aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <p className="text-sm font-semibold tracking-tight">FuelRoute</p>
            <p className="hidden truncate text-xs text-slate-600 sm:block dark:text-slate-300">Fuel stop planning</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <ImportDialog onImport={importJson} />
          <Button
            type="button"
            variant="outline"
            size="icon"
            aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            onClick={toggle}
          >
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </Button>
        </div>
      </header>
      <div className="flex min-h-0 flex-1 overflow-hidden">
        <aside
          className={cn(
            "h-full max-h-full min-h-0 shrink-0 flex-col overflow-hidden border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900",
            panelOpen ? "flex" : "hidden",
            "max-lg:fixed max-lg:inset-x-0 max-lg:top-14 max-lg:bottom-0 max-lg:z-30",
            "lg:flex lg:border-r",
            collapsed ? "lg:w-12 lg:min-w-12 lg:max-w-12" : "lg:w-[380px] lg:min-w-[360px] lg:max-w-[400px]",
          )}
        >
          <div className={cn("flex min-h-0 flex-1 flex-col overflow-hidden", collapsed && "lg:hidden")}>
            <Planner
              busy={busy}
              error={error}
              trip={trip}
              requestJson={requestJson}
              selectedStop={selectedStop}
              onSelectStop={setSelectedStop}
              onSubmit={submit}
              onCancel={cancel}
              onClose={() => setPanelOpen(false)}
              onCollapse={() => setCollapsed(true)}
            />
          </div>
          {collapsed && (
            <div className="hidden h-full items-start justify-center pt-2 lg:flex">
              <Button type="button" variant="ghost" size="icon" aria-label="Expand panel" onClick={() => setCollapsed(false)}>
                <PanelLeftOpen size={16} />
              </Button>
            </div>
          )}
        </aside>
        <MapCanvas
          trip={trip}
          selectedStop={selectedStop}
          onSelectStop={setSelectedStop}
          theme={theme}
          panelOpen={panelOpen}
          onOpenPanel={() => setPanelOpen(true)}
        />
      </div>
    </div>
  );
}

function useTheme() {
  const [theme, setTheme] = useState<"light" | "dark">(() =>
    document.documentElement.classList.contains("dark") ? "dark" : "light",
  );
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    try {
      localStorage.setItem("fuelroute-theme", theme);
    } catch {
      /* private mode */
    }
  }, [theme]);
  return {
    theme,
    toggle: () => setTheme((current) => (current === "dark" ? "light" : "dark")),
  };
}

function tokenFromPath(path: string): string | null {
  const match = path.match(/^\/plan\/([A-Za-z0-9_-]{22,64})\/?$/);
  return match?.[1] ?? null;
}
