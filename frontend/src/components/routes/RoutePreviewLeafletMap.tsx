"use client";

import { useEffect, useMemo, useState } from "react";
import { CircleMarker, MapContainer, Polyline, TileLayer, useMap } from "react-leaflet";
import type { LatLngExpression } from "leaflet";
import "leaflet/dist/leaflet.css";

type ViewMode = "reference" | "overlap" | "deviation";
type BaseLayer = "satellite" | "osm";

function toLatLngs(points: number[][]): [number, number][] {
  return points
    .filter((point) => Number.isFinite(point[0]) && Number.isFinite(point[1]))
    .map((point) => [point[0], point[1]]);
}

function deviationColor(meters: number | undefined): string {
  if (meters == null || !Number.isFinite(meters)) return "#94a3b8";
  if (meters < 15) return "#15803d";
  if (meters < 30) return "#ca8a04";
  if (meters < 50) return "#ea580c";
  return "#dc2626";
}

function FitRoute({ positions }: { positions: [number, number][] }) {
  const map = useMap();
  useEffect(() => {
    if (positions.length < 2) return;
    map.fitBounds(positions, { padding: [28, 28], maxZoom: 17 });
  }, [map, positions]);
  return null;
}

export default function RoutePreviewLeafletMap({
  reference,
  comparison = [],
  deviations = [],
  mode,
}: {
  reference: number[][];
  comparison?: number[][];
  deviations?: number[];
  mode: ViewMode;
}) {
  const [layer, setLayer] = useState<BaseLayer>("satellite");
  const referenceLine = useMemo(() => toLatLngs(reference), [reference]);
  const comparisonLine = useMemo(() => toLatLngs(comparison), [comparison]);
  const fitPositions = useMemo(
    () => [...referenceLine, ...comparisonLine],
    [referenceLine, comparisonLine],
  );
  const center: LatLngExpression = fitPositions[0] ?? [65, 12];

  return (
    <div className="space-y-2">
      <div className="flex gap-2">
        <button
          type="button"
          className={`rounded-md border px-3 py-1 text-sm ${layer === "satellite" ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300"}`}
          onClick={() => setLayer("satellite")}
        >
          Satellitt
        </button>
        <button
          type="button"
          className={`rounded-md border px-3 py-1 text-sm ${layer === "osm" ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300"}`}
          onClick={() => setLayer("osm")}
        >
          Kart
        </button>
      </div>
      <div className="route-map h-80 overflow-hidden rounded-lg border border-slate-200">
        <MapContainer center={center} zoom={14} scrollWheelZoom={false} className="h-full w-full" attributionControl>
          {layer === "satellite" ? (
            <>
              <TileLayer
                attribution="Satellitt: Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community"
                url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
                maxZoom={19}
              />
              <TileLayer
                attribution="Stedsnavn &copy; Esri"
                url="https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"
                maxZoom={19}
              />
            </>
          ) : (
            <TileLayer
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-bidragsytere'
              url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
              maxZoom={19}
            />
          )}
          <FitRoute positions={fitPositions} />
          {mode !== "deviation" && referenceLine.length > 1 ? (
            <>
              <Polyline positions={referenceLine} pathOptions={{ color: "#ffffff", weight: 7, opacity: 0.85 }} />
              <Polyline positions={referenceLine} pathOptions={{ color: "#1d4ed8", weight: 4 }} />
            </>
          ) : null}
          {mode === "overlap" && comparisonLine.length > 1 ? (
            <Polyline
              positions={comparisonLine}
              pathOptions={{ color: "#ea580c", weight: 3, dashArray: "6 6" }}
            />
          ) : null}
          {mode === "deviation" && referenceLine.length > 1 ? (
            <Polyline positions={referenceLine} pathOptions={{ color: "#e2e8f0", weight: 6, opacity: 0.9 }} />
          ) : null}
          {mode === "deviation" && comparisonLine.length > 1
            ? comparisonLine.slice(1).map((point, index) => {
                const previous = comparisonLine[index];
                const left = deviations[index];
                const right = deviations[index + 1];
                const meters = left == null || right == null ? left ?? right : Math.max(left, right);
                return (
                  <Polyline
                    key={`deviation-${index}`}
                    positions={[previous, point]}
                    pathOptions={{ color: deviationColor(meters), weight: 4 }}
                  />
                );
              })
            : null}
          {referenceLine.length > 1 ? (
            <>
              <CircleMarker center={referenceLine[0]} radius={6} pathOptions={{ color: "#1e3a8a", fillColor: "#2563eb", fillOpacity: 1 }} />
              <CircleMarker
                center={referenceLine[referenceLine.length - 1]}
                radius={6}
                pathOptions={{ color: "#0f172a", fillColor: "#0f172a", fillOpacity: 1 }}
              />
            </>
          ) : null}
        </MapContainer>
      </div>
    </div>
  );
}
