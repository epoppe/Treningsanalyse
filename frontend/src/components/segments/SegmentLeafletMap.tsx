"use client";

import { useEffect, useMemo, useState } from "react";
import { CircleMarker, MapContainer, Polyline, TileLayer, useMap } from "react-leaflet";
import type { LatLngExpression } from "leaflet";
import "leaflet/dist/leaflet.css";

type BaseLayer = "satellite" | "osm";

function toLatLngs(points: number[][]): [number, number][] {
  return points
    .filter((point) => Number.isFinite(point[0]) && Number.isFinite(point[1]))
    .map((point) => [point[0], point[1]]);
}

function FitRoute({ positions }: { positions: [number, number][] }) {
  const map = useMap();
  useEffect(() => {
    if (positions.length < 2) return;
    map.fitBounds(positions, { padding: [28, 28], maxZoom: 17 });
  }, [map, positions]);
  return null;
}

export default function SegmentLeafletMap({
  points,
  track = [],
  highlight = false,
}: {
  points: number[][];
  track?: number[][];
  highlight?: boolean;
}) {
  const [layer, setLayer] = useState<BaseLayer>("satellite");
  const route = useMemo(() => toLatLngs(points), [points]);
  const fullTrack = useMemo(() => toLatLngs(track), [track]);
  const fitPositions = fullTrack.length > 1 ? fullTrack : route;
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
      <div className="segment-map h-72 overflow-hidden rounded-lg border border-slate-200">
        <MapContainer
          center={center}
          zoom={14}
          scrollWheelZoom={false}
          className="h-full w-full"
          attributionControl
        >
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
          {fullTrack.length > 1 ? (
            <Polyline positions={fullTrack} pathOptions={{ color: "#e2e8f0", weight: 4, opacity: 0.9 }} />
          ) : null}
          {route.length > 1 ? (
            <>
              <Polyline
                positions={route}
                pathOptions={{ color: highlight ? "#2dd4bf" : "#f8fafc", weight: highlight ? 6 : 5 }}
              />
              <CircleMarker center={route[0]} radius={6} pathOptions={{ color: "#14532d", fillColor: "#22c55e", fillOpacity: 1 }} />
              <CircleMarker
                center={route[route.length - 1]}
                radius={6}
                pathOptions={{ color: "#7f1d1d", fillColor: "#ef4444", fillOpacity: 1 }}
              />
            </>
          ) : null}
        </MapContainer>
      </div>
    </div>
  );
}
