"use client";

import dynamic from "next/dynamic";

const SegmentLeafletMap = dynamic(() => import("./SegmentLeafletMap"), {
  ssr: false,
  loading: () => <p className="text-sm text-slate-600">Laster kart…</p>,
});

export function SegmentMap({
  points,
  highlight = false,
  track = [],
}: {
  points: number[][];
  highlight?: boolean;
  track?: number[][];
}) {
  if (points.length < 2 && track.length < 2) {
    return <p className="text-sm text-slate-600">Ingen kartgeometri.</p>;
  }
  return <SegmentLeafletMap points={points} track={track} highlight={highlight} />;
}
