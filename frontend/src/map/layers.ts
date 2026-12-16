/** MapLibre sources/layers for route halo, clustered candidates, recommended stops, offsets. */
import type { GeoJSONSource, Map as MapLibreMap, StyleSpecification } from "maplibre-gl";
import { BAND_COLOR, stationMarkerImage } from "@/map/pump";

export const LIGHT_STYLE = "https://tiles.openfreemap.org/styles/positron";
export const DARK_STYLE = "https://tiles.openfreemap.org/styles/dark";

export const BLANK_LIGHT_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: "background", type: "background", paint: { "background-color": "#e2e8f0" } }],
};

export const BLANK_DARK_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: "background", type: "background", paint: { "background-color": "#0f172a" } }],
};

export function styleFor(theme: "light" | "dark", offline: boolean): string | StyleSpecification {
  if (offline) {
    return structuredClone(theme === "dark" ? BLANK_DARK_STYLE : BLANK_LIGHT_STYLE) as StyleSpecification;
  }
  return theme === "dark" ? DARK_STYLE : LIGHT_STYLE;
}

const EMPTY = { type: "FeatureCollection" as const, features: [] };

function ensureStationImages(map: MapLibreMap) {
  for (const [band, color] of Object.entries(BAND_COLOR) as [keyof typeof BAND_COLOR, string][]) {
    const id = `station-${band}`;
    if (!map.hasImage(id)) map.addImage(id, stationMarkerImage(color), { pixelRatio: 2 });
  }
}

export function ensureTripLayers(map: MapLibreMap) {
  if (map.getSource("route")) return;
  ensureStationImages(map);
  map.addSource("route", { type: "geojson", data: EMPTY });
  map.addSource("offsets", { type: "geojson", data: EMPTY });
  map.addSource("candidates", {
    type: "geojson",
    data: EMPTY,
    cluster: true,
    clusterRadius: 48,
    clusterMaxZoom: 11,
  });
  map.addLayer({
    id: "route-halo",
    type: "line",
    source: "route",
    layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": "#bfdbfe", "line-width": 8, "line-opacity": 0.95 },
  });
  map.addLayer({
    id: "route-line",
    type: "line",
    source: "route",
    layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": "#1d4ed8", "line-width": 3.5 },
  });
  map.addLayer({
    id: "offset-line",
    type: "line",
    source: "offsets",
    layout: { "line-cap": "round", "line-join": "round" },
    paint: {
      "line-color": "#0f766e",
      "line-width": 2,
      "line-dasharray": [0.8, 1.4],
      "line-opacity": 0.95,
    },
  });
  map.addLayer({
    id: "candidate-clusters",
    type: "circle",
    source: "candidates",
    filter: ["has", "point_count"],
    paint: {
      "circle-color": "#0f172a",
      "circle-radius": ["step", ["get", "point_count"], 18, 8, 22, 20, 26],
      "circle-stroke-width": 3,
      "circle-stroke-color": "#020617",
    },
  });
  map.addLayer({
    id: "candidate-count",
    type: "symbol",
    source: "candidates",
    filter: ["has", "point_count"],
    layout: {
      "text-field": ["get", "point_count_abbreviated"],
      "text-font": ["Noto Sans Regular"],
      "text-size": 14,
    },
    paint: { "text-color": "#f8fafc", "text-halo-color": "#020617", "text-halo-width": 0.6 },
  });
  map.addLayer({
    id: "candidate-point",
    type: "symbol",
    source: "candidates",
    filter: ["!", ["has", "point_count"]],
    layout: {
      "icon-image": ["match", ["get", "band"], "low", "station-low", "mid", "station-mid", "high", "station-high", "station-mid"],
      "icon-size": 1,
      "icon-anchor": "center",
      "icon-allow-overlap": true,
    },
  });
  map.addLayer({
    id: "candidate-price",
    type: "symbol",
    source: "candidates",
    minzoom: 11,
    filter: ["!", ["has", "point_count"]],
    layout: {
      "text-field": ["concat", "$", ["get", "price"]],
      "text-font": ["Noto Sans Regular"],
      "text-size": 12,
      "text-offset": [0, 1.35],
      "text-anchor": "top",
      "text-allow-overlap": false,
    },
    paint: {
      "text-color": "#f8fafc",
      "text-halo-color": "#020617",
      "text-halo-width": 1.6,
    },
  });
}

export function setGeoJson(map: MapLibreMap, id: string, data: object) {
  const source = map.getSource(id) as GeoJSONSource | undefined;
  source?.setData(data as Parameters<GeoJSONSource["setData"]>[0]);
}

export function setLayerVisible(map: MapLibreMap, id: string, visible: boolean) {
  if (!map.getLayer(id)) return;
  map.setLayoutProperty(id, "visibility", visible ? "visible" : "none");
}
