/**
 * MapLibre map: route GeoJSON from the API, clustered candidates, unclustered recommended
 * stops, dashed detour offsets (display-only). Map clicks and the stop list share
 * selectedStop; popups use text nodes only. Basemap tiles are OpenFreeMap (not Geoapify).
 */
import { ChevronDown, Layers, LocateFixed } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import {
  FullscreenControl,
  Map as MlMap,
  Marker,
  NavigationControl,
  Popup,
  type GeoJSONSource,
  type MapLayerMouseEvent,
  setWorkerUrl,
} from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import "maplibre-gl/dist/maplibre-gl.css";
import type { CandidateStation, OptimizedStop, TripResponse } from "@/api/types";
import { Button } from "@/components/ui/button";
import { candidateFeatures, offsetFeatures, routeFeature, tripBounds } from "@/lib/geo";
import { formatGallons, formatUsd } from "@/lib/quantities";
import type { PriceBand } from "@/lib/priceBands";
import { ensureTripLayers, setGeoJson, setLayerVisible, styleFor } from "@/map/layers";
import { BAND_COLOR, pumpIconSvg, RECOMMENDED_COLOR } from "@/map/pump";

setWorkerUrl(workerUrl);

interface MapCanvasProps {
  trip: TripResponse | null;
  selectedStop: number | null;
  onSelectStop: (stopNumber: number) => void;
  theme: "light" | "dark";
  panelOpen: boolean;
  onOpenPanel: () => void;
}

export function MapCanvas({ trip, selectedStop, onSelectStop, theme, panelOpen, onOpenPanel }: MapCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MlMap | null>(null);
  const markersRef = useRef<Marker[]>([]);
  const popupRef = useRef<Popup | null>(null);
  const fittedRef = useRef<TripResponse | null>(null);
  const [tilesFailed, setTilesFailed] = useState(false);
  const [layersOpen, setLayersOpen] = useState(false);
  const [showRoute, setShowRoute] = useState(true);
  const [showStops, setShowStops] = useState(true);
  const [showStations, setShowStations] = useState(true);
  const [showOffsets, setShowOffsets] = useState(true);
  const [bands, setBands] = useState<Record<PriceBand, boolean>>({ low: true, mid: true, high: true });
  const latest = useRef({ trip, selectedStop, onSelectStop });
  latest.current = { trip, selectedStop, onSelectStop };
  const view = useRef({ showRoute, showStops, showStations, showOffsets, bands });
  view.current = { showRoute, showStops, showStations, showOffsets, bands };
  const drawRef = useRef<(map: MlMap) => void>(() => {});
  const offlineBasemap = useRef(new URLSearchParams(window.location.search).get("basemap") === "off");

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const map = new MlMap({
      container,
      style: styleFor(
        document.documentElement.classList.contains("dark") ? "dark" : "light",
        offlineBasemap.current,
      ),
      center: [-98.35, 39.5],
      zoom: 3.4,
      fadeDuration: prefersReducedMotion() ? 0 : 200,
      attributionControl: { compact: false },
    });
    map.addControl(new NavigationControl({ showCompass: false }), "top-right");
    map.addControl(new FullscreenControl(), "top-right");

    const onCluster = (event: MapLayerMouseEvent) => {
      const feature = event.features?.[0];
      const source = map.getSource("candidates") as GeoJSONSource | undefined;
      if (!feature || feature.geometry.type !== "Point" || !source) return;
      const clusterId = feature.properties?.cluster_id;
      if (clusterId == null) return;
      const center = feature.geometry.coordinates as [number, number];
      void source.getClusterExpansionZoom(Number(clusterId)).then((zoom) => {
        map.easeTo({ center, zoom, duration: prefersReducedMotion() ? 0 : 400 });
      });
    };
    const onPoint = (event: MapLayerMouseEvent) => {
      const feature = event.features?.[0];
      if (!feature || feature.geometry.type !== "Point") return;
      const props = feature.properties ?? {};
      openPopup(map, feature.geometry.coordinates as [number, number], candidateRows(props), popupRef);
    };
    const onEnter = () => {
      map.getCanvas().style.cursor = "pointer";
    };
    const onLeave = () => {
      map.getCanvas().style.cursor = "";
    };
    const onStyle = () => {
      ensureTripLayers(map);
      map.off("click", "candidate-clusters", onCluster);
      map.off("click", "candidate-point", onPoint);
      map.off("mouseenter", "candidate-point", onEnter);
      map.off("mouseleave", "candidate-point", onLeave);
      map.on("click", "candidate-clusters", onCluster);
      map.on("click", "candidate-point", onPoint);
      map.on("mouseenter", "candidate-point", onEnter);
      map.on("mouseleave", "candidate-point", onLeave);
      drawRef.current(map);
    };
    const onError = (event: { error?: { message?: string } }) => {
      const message = String(event.error?.message ?? "");
      if (/style|AJAX|tile|fetch|Failed to/i.test(message)) setTilesFailed(true);
    };
    map.on("style.load", onStyle);
    map.on("error", onError);
    mapRef.current = map;
    const observer = new ResizeObserver(() => map.resize());
    observer.observe(container);
    return () => {
      observer.disconnect();
      clearMarkers(markersRef.current);
      popupRef.current?.remove();
      map.remove();
      mapRef.current = null;
    };
  }, []);

  const appliedTheme = useRef(theme);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || appliedTheme.current === theme) return;
    appliedTheme.current = theme;
    setTilesFailed(false);
    map.setStyle(styleFor(theme, offlineBasemap.current));
  }, [theme]);

  drawRef.current = (map: MlMap) => {
    const flags = view.current;
    const current = latest.current.trip;
    setLayerVisible(map, "route-halo", flags.showRoute);
    setLayerVisible(map, "route-line", flags.showRoute);
    setLayerVisible(map, "offset-line", flags.showOffsets);
    setLayerVisible(map, "candidate-clusters", flags.showStations);
    setLayerVisible(map, "candidate-count", flags.showStations);
    setLayerVisible(map, "candidate-point", flags.showStations);
    setLayerVisible(map, "candidate-price", flags.showStations);
    if (!current) {
      setGeoJson(map, "route", { type: "FeatureCollection", features: [] });
      setGeoJson(map, "offsets", { type: "FeatureCollection", features: [] });
      setGeoJson(map, "candidates", { type: "FeatureCollection", features: [] });
      replaceMarkers(map, null);
      return;
    }
    setGeoJson(map, "route", routeFeature(current));
    setGeoJson(map, "offsets", flags.showOffsets ? offsetFeatures(current) : { type: "FeatureCollection", features: [] });
    setGeoJson(
      map,
      "candidates",
      flags.showStations ? candidateFeatures(current, flags.bands) : { type: "FeatureCollection", features: [] },
    );
    replaceMarkers(map, flags.showStops ? current : null);
    if (fittedRef.current !== current) {
      fittedRef.current = current;
      const bounds = tripBounds(current);
      if (bounds) {
        map.fitBounds(bounds, {
          padding: { top: 52, right: 44, bottom: 36, left: 48 },
          maxZoom: 12,
          duration: prefersReducedMotion() || offlineBasemap.current ? 0 : 700,
        });
      }
    }
  };

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !map.getSource("route")) return;
    drawRef.current(map);
  }, [trip, selectedStop, showRoute, showStops, showStations, showOffsets, bands]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !trip || selectedStop == null || !map.getSource("route")) return;
    const stop = trip.optimized_stops?.find((item) => item.stop_number === selectedStop);
    if (!stop?.coordinates) return;
    map.easeTo({
      center: [stop.coordinates.lon, stop.coordinates.lat],
      zoom: Math.max(map.getZoom(), 10),
      duration: prefersReducedMotion() || offlineBasemap.current ? 0 : 500,
    });
  }, [selectedStop, trip]);

function replaceMarkers(map: MlMap, current: TripResponse | null) {
    clearMarkers(markersRef.current);
    markersRef.current = [];
    if (!current) return;
    if (current.start) markersRef.current.push(endpointMarker(map, current.start.lon, current.start.lat, "A", "Start"));
    if (current.finish) markersRef.current.push(endpointMarker(map, current.finish.lon, current.finish.lat, "B", "Destination"));
    const stations = new Map((current.candidates?.stations ?? []).map((station) => [station.opis_id, station]));
    for (const stop of current.optimized_stops ?? []) {
      if (!stop.coordinates) continue;
      const selected = stop.stop_number === latest.current.selectedStop;
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("aria-label", `Map stop ${stop.stop_number}, ${stop.station_name ?? stop.station_id}`);
      button.style.cssText = markerStyle(selected);
      button.append(pumpIconSvg(26), stopBadge(stop.stop_number), priceLabel(stop.price_usd_per_gallon));
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        latest.current.onSelectStop(stop.stop_number);
        openPopup(
          map,
          [stop.coordinates!.lon, stop.coordinates!.lat],
          stopRows(stop, stations.get(stop.station_id)),
          popupRef,
        );
      });
      markersRef.current.push(new Marker({ element: button, anchor: "center" }).setLngLat([stop.coordinates.lon, stop.coordinates.lat]).addTo(map));
    }
  }

  function fit() {
    const map = mapRef.current;
    const current = latest.current.trip;
    if (!map || !current) return;
    const bounds = tripBounds(current);
    if (!bounds) return;
    map.fitBounds(bounds, { padding: 64, maxZoom: 12, duration: prefersReducedMotion() ? 0 : 600 });
  }

  return (
    <section aria-label="Route map" className="relative h-full min-h-0 min-w-0 flex-1 overflow-hidden bg-slate-200 dark:bg-slate-900">
      <div ref={containerRef} className="absolute inset-0" />
      <div className="pointer-events-none absolute inset-0 z-10">
        <div className="pointer-events-auto absolute top-3 left-3 flex flex-col items-start gap-2">
          <Button type="button" variant="outline" size="sm" onClick={fit} disabled={!trip}>
            <LocateFixed size={14} />
            Fit route
          </Button>
          <div className="w-44 rounded-lg border border-slate-200 bg-white/95 p-2 text-xs shadow-sm dark:border-slate-700 dark:bg-slate-900/95">
            <button
              type="button"
              className="flex w-full items-center justify-between font-medium"
              aria-expanded={layersOpen}
              onClick={() => setLayersOpen((open) => !open)}
            >
              <span className="inline-flex items-center gap-1.5">
                <Layers size={14} /> Layers
              </span>
              <ChevronDown size={14} className={layersOpen ? "rotate-180" : ""} />
            </button>
            {layersOpen && (
              <div className="mt-2 space-y-1.5">
                <Toggle label="Road route" checked={showRoute} onChange={setShowRoute} />
                <Toggle label="Recommended stops" checked={showStops} onChange={setShowStops} />
                <Toggle label="Other stations" checked={showStations} onChange={setShowStations} />
                <Toggle label="Estimated offsets" checked={showOffsets} onChange={setShowOffsets} />
                <p className="pt-1 text-[11px] leading-snug text-slate-600 dark:text-slate-300">
                  Price filters hide station markers only. The optimizer already used every eligible station.
                </p>
                <Toggle label="Lower prices" checked={bands.low} onChange={(checked) => setBands((prev) => ({ ...prev, low: checked }))} />
                <Toggle label="Middle prices" checked={bands.mid} onChange={(checked) => setBands((prev) => ({ ...prev, mid: checked }))} />
                <Toggle label="Higher prices" checked={bands.high} onChange={(checked) => setBands((prev) => ({ ...prev, high: checked }))} />
              </div>
            )}
          </div>
        </div>
        {tilesFailed && (
          <p role="status" className="pointer-events-none absolute top-16 right-3 left-3 z-10 mx-auto max-w-md rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950 lg:left-auto dark:border-amber-800 dark:bg-amber-950 dark:text-amber-50">
            Basemap tiles did not load. Recommended stops and prices stay in the planner.
          </p>
        )}
        {!panelOpen && (
          <Button type="button" className="pointer-events-auto absolute right-3 bottom-4 lg:hidden" onClick={onOpenPanel}>
            Plan
          </Button>
        )}
        <Legend />
      </div>
    </section>
  );
}

function Legend() {
  const [open, setOpen] = useState(false);
  return (
    <div className="pointer-events-auto absolute bottom-3 left-3 max-w-[16rem] text-[11px] leading-snug text-slate-700 dark:text-slate-200">
      <p className="mb-1 rounded bg-slate-900/80 px-2 py-1 text-[11px] text-white">
        Dashed offsets are estimated, not roads.
      </p>
      <div className="rounded-lg border border-slate-200 bg-white/95 shadow-sm dark:border-slate-700 dark:bg-slate-900/95">
        <button
          type="button"
          className="flex w-full items-center justify-between px-2 py-1.5 font-medium"
          aria-expanded={open}
          onClick={() => setOpen((value) => !value)}
        >
          Legend
          <ChevronDown size={14} className={open ? "rotate-180" : ""} />
        </button>
        {open && (
          <ul className="space-y-1 border-t border-slate-200 px-2 py-2 dark:border-slate-700">
            <li className="flex items-center gap-2"><span className="h-1 w-6 rounded bg-blue-700" /> Road route</li>
            <li className="flex items-center gap-2"><MarkerSwatch color={RECOMMENDED_COLOR} badge="1" /> Recommended stop</li>
            <li className="flex items-center gap-2"><MarkerSwatch color={BAND_COLOR.low} /> Lower third of prices</li>
            <li className="flex items-center gap-2"><MarkerSwatch color={BAND_COLOR.mid} /> Middle third</li>
            <li className="flex items-center gap-2"><MarkerSwatch color={BAND_COLOR.high} /> Higher third</li>
            <li className="flex items-center gap-2"><span className="inline-flex h-6 w-6 items-center justify-center rounded-full border-2 border-slate-950 bg-slate-800 text-[11px] font-semibold text-white">12</span> Clustered stations</li>
            <li className="flex items-center gap-2"><span className="h-0.5 w-6 border-t-2 border-dashed border-teal-700" /> Estimated offset, not a road</li>
            <li className="text-slate-600 dark:text-slate-300">© OpenFreeMap © OpenMapTiles © OpenStreetMap. Tiles are not routing calls. Recommended prices stay on the marker. Other prices appear when zoomed in.</li>
          </ul>
        )}
      </div>
    </div>
  );
}

function MarkerSwatch({ color, badge }: { color: string; badge?: string }) {
  return (
    <span
      className="relative inline-flex h-5 w-5 items-center justify-center rounded-full"
      style={{ background: color, boxShadow: "0 0 0 2px #020617" }}
      aria-hidden="true"
    >
      <svg viewBox="0 0 24 24" className="h-3.5 w-3.5">
        <rect x="4" y="3" width="11" height="17" rx="1.4" fill="#fff" />
        <rect x="6" y="5" width="7" height="4.5" rx="0.6" fill={color} />
        <path d="M15 6.5c4.2 0 6 2.4 6 5.2 0 2-1.4 3.4-3.2 3.4" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" />
        <circle cx="17.2" cy="16.2" r="1.3" fill="#fff" />
      </svg>
      {badge && (
        <span className="absolute -top-1.5 -right-1.5 flex h-3.5 w-3.5 items-center justify-center rounded-full border border-teal-800 bg-white text-[8px] font-bold text-teal-800">
          {badge}
        </span>
      )}
    </span>
  );
}

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (checked: boolean) => void }) {
  return (
    <label className="flex items-center gap-2">
      <input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} />
      {label}
    </label>
  );
}

function markerStyle(selected: boolean): string {
  const size = selected ? 48 : 46;
  return [
    "position:relative",
    `width:${size}px`,
    `height:${size}px`,
    "padding:0",
    "border-radius:999px",
    `background:${RECOMMENDED_COLOR}`,
    "border:3px solid #f8fafc",
    "box-shadow:0 0 0 3px #020617, 0 2px 6px rgba(0,0,0,.45)",
    "display:flex",
    "align-items:center",
    "justify-content:center",
    "cursor:pointer",
    "overflow:visible",
    `z-index:${selected ? 5 : 3}`,
  ].join(";");
}

function priceLabel(price: string): HTMLSpanElement {
  const label = document.createElement("span");
  label.textContent = formatUsd(price);
  label.style.cssText = [
    "position:absolute",
    "top:calc(100% + 4px)",
    "left:50%",
    "transform:translateX(-50%)",
    "padding:1px 6px",
    "border-radius:8px",
    "border:2px solid #5eead4",
    "background:#042f2e",
    "color:#f8fafc",
    "font:700 12px Inter,sans-serif",
    "line-height:16px",
    "white-space:nowrap",
    "pointer-events:none",
  ].join(";");
  return label;
}

function stopBadge(stopNumber: number): HTMLSpanElement {
  const badge = document.createElement("span");
  badge.textContent = String(stopNumber);
  badge.style.cssText = [
    "position:absolute",
    "top:-6px",
    "right:-6px",
    "display:flex",
    "width:18px",
    "height:18px",
    "align-items:center",
    "justify-content:center",
    "border-radius:999px",
    "border:2px solid #0f766e",
    "background:#ffffff",
    "color:#0f766e",
    "font:700 11px Inter,sans-serif",
    "pointer-events:none",
  ].join(";");
  return badge;
}

function endpointMarker(map: MlMap, lon: number, lat: number, letter: string, label: string) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = letter;
  button.setAttribute("aria-label", label);
  button.style.cssText = [
    "width:26px",
    "height:26px",
    "border-radius:6px",
    "border:2px solid white",
    "background:#0f172a",
    "color:white",
    "font:600 12px Inter,sans-serif",
    "cursor:default",
  ].join(";");
  return new Marker({ element: button, anchor: "center" }).setLngLat([lon, lat]).addTo(map);
}

function clearMarkers(markers: Marker[]) {
  for (const marker of markers) marker.remove();
}

function prefersReducedMotion() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function openPopup(
  map: MlMap,
  lngLat: [number, number],
  rows: Array<[string, string]>,
  popupRef: { current: Popup | null },
) {
  popupRef.current?.remove();
  const root = document.createElement("div");
  for (const [label, value] of rows) {
    const row = document.createElement("p");
    row.style.margin = "0 0 4px";
    row.style.font = "13px/1.4 Inter, sans-serif";
    row.style.color = "#0f172a";
    const name = document.createElement("span");
    name.textContent = `${label}: `;
    name.style.color = "#475569";
    const text = document.createElement("span");
    text.textContent = value;
    row.append(name, text);
    root.append(row);
  }
  popupRef.current = new Popup({ closeButton: true, maxWidth: "280px" }).setLngLat(lngLat).setDOMContent(root).addTo(map);
}

function candidateRows(props: Record<string, unknown>): Array<[string, string]> {
  const rows: Array<[string, string]> = [
    ["Station", text(props.name)],
    ["Location", `${text(props.address)}, ${text(props.place)}`],
    ["Median price", `${formatUsd(text(props.price))} / gal`],
    ["Estimated offset", `${text(props.detour_m)} m`],
  ];
  if (text(props.detour_verified) !== "yes") {
    rows.push(["Access", "Straight-line offset only. Not a confirmed road."]);
  }
  rows.push(["Price observations", text(props.observations)]);
  rows.push(["Provenance", `${text(props.location_source)} · ${text(props.match_method)}`]);
  if (text(props.ambiguous) === "yes") rows.push(["Price note", "More than one distinct price was observed."]);
  return rows;
}

function stopRows(stop: OptimizedStop, station: CandidateStation | undefined): Array<[string, string]> {
  const rows: Array<[string, string]> = [
    ["Stop", String(stop.stop_number)],
    ["Station", stop.station_name ?? stop.station_id],
    ["Location", stop.station_address ?? "Coordinates only"],
    ["Price", `${formatUsd(stop.price_usd_per_gallon)} / gal`],
    ["Purchase", formatGallons(stop.gallons_purchased)],
    ["Purchase cost", formatUsd(stop.purchase_cost_usd)],
    ["Fuel on arrival", formatGallons(stop.fuel_on_arrival_gallons)],
    ["Fuel on departure", formatGallons(stop.fuel_on_departure_gallons)],
  ];
  if (station) {
    rows.push(["Estimated offset", `${Math.round(station.estimated_detour_m)} m`]);
    if (!station.detour_verified) rows.push(["Access", "Straight-line offset only. Not a confirmed road."]);
    rows.push(["Provenance", `${station.location_source} · ${station.match_method}`]);
  }
  return rows;
}

function text(value: unknown): string {
  if (value == null) return "—";
  return String(value);
}
