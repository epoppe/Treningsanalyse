"use client";

export interface RouteFilters {
  period: "3m" | "6m" | "12m" | "3y" | "all";
  sameDirection: boolean;
  similarTemperature: boolean;
  minSimilarity: number;
  sportType: string;
}

export function RouteSelector({
  filters,
  onChange,
}: {
  filters: RouteFilters;
  onChange: (next: RouteFilters) => void;
}) {
  return (
    <div className="mt-3 flex flex-wrap gap-2 text-sm">
      <label className="flex min-h-11 items-center gap-2">
        Periode
        <select
          className="rounded-md border border-slate-300 px-2 py-1"
          value={filters.period}
          onChange={(event) => onChange({ ...filters, period: event.target.value as RouteFilters["period"] })}
        >
          <option value="3m">Siste 3 måneder</option>
          <option value="6m">Siste 6 måneder</option>
          <option value="12m">Siste 12 måneder</option>
          <option value="3y">Siste 3 år</option>
          <option value="all">Hele historikken</option>
        </select>
      </label>
      <label className="flex min-h-11 items-center gap-2">
        <input
          type="checkbox"
          checked={filters.sameDirection}
          onChange={(event) => onChange({ ...filters, sameDirection: event.target.checked })}
        />
        Samme løpsretning
      </label>
      <label className="flex min-h-11 items-center gap-2">
        <input
          type="checkbox"
          checked={filters.similarTemperature}
          onChange={(event) => onChange({ ...filters, similarTemperature: event.target.checked })}
        />
        Tilsvarende temperatur
      </label>
      <label className="flex min-h-11 items-center gap-2">
        Aktivitetstype
        <select
          className="rounded-md border border-slate-300 px-2 py-1"
          value={filters.sportType}
          onChange={(event) => onChange({ ...filters, sportType: event.target.value })}
        >
          <option value="all">Alle løpetyper</option>
          <option value="running">Løping</option>
          <option value="trail_running">Terrengløp</option>
          <option value="street_running">Gateløp</option>
          <option value="track_running">Baneløp</option>
        </select>
      </label>
      <label className="flex min-h-11 items-center gap-2">
        Minimum rutelikhet
        <input
          type="number"
          min={0}
          max={100}
          className="w-16 rounded-md border border-slate-300 px-2 py-1"
          value={filters.minSimilarity}
          onChange={(event) => onChange({ ...filters, minSimilarity: Number(event.target.value) })}
        />
      </label>
    </div>
  );
}
