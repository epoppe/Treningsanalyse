"use client";

import { useEffect } from "react";
import { useMap } from "react-leaflet";
import type { Map as LeafletMap } from "leaflet";

function mapReady(map: LeafletMap): boolean {
  try {
    const container = map.getContainer();
    return Boolean(
      container?.isConnected
      && container.clientWidth > 0
      && container.clientHeight > 0
      && map.getPane("mapPane"),
    );
  } catch {
    return false;
  }
}

function fitRoute(map: LeafletMap, positions: [number, number][]) {
  if (!mapReady(map) || positions.length < 2) return;
  try {
    map.fitBounds(positions, { padding: [28, 28], maxZoom: 17, animate: false });
  } catch {
    // Kartet kan være fjernet mens fanen byttes.
  }
}

function stopMap(map: LeafletMap) {
  try {
    if (map.getPane("mapPane")) map.stop();
  } catch {
    // Leaflet kaster hvis kartflaten allerede er fjernet.
  }
}

export function FitLeafletBounds({ positions }: { positions: [number, number][] }) {
  const map = useMap();

  useEffect(() => {
    fitRoute(map, positions);
    return () => stopMap(map);
  }, [map, positions]);

  useEffect(() => {
    const container = map.getContainer();
    let visible = container.clientWidth > 0 && container.clientHeight > 0;
    const observer = new ResizeObserver(() => {
      if (!mapReady(map)) {
        visible = false;
        return;
      }
      try {
        map.invalidateSize({ animate: false });
      } catch {
        return;
      }
      if (!visible) fitRoute(map, positions);
      visible = true;
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, [map, positions]);

  return null;
}
