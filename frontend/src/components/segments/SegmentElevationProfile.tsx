"use client";

export function SegmentElevationProfile({
  altitudes,
  highlight = false,
}: {
  altitudes: Array<number | null | undefined>;
  highlight?: boolean;
}) {
  const values = altitudes.filter((value): value is number => value != null && Number.isFinite(value));
  if (values.length < 2) {
    return <p className="text-sm text-slate-600">Høydeprofil mangler.</p>;
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(max - min, 1);
  const width = 320;
  const height = 120;
  const path = values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * (width - 16) + 8;
      const y = height - 8 - ((value - min) / span) * (height - 16);
      return `${index === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-32 w-full rounded-lg border border-slate-200 bg-white" role="img" aria-label="Høydeprofil">
      <path d={path} fill="none" stroke={highlight ? "#0f766e" : "#334155"} strokeWidth={2} />
    </svg>
  );
}
