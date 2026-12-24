"use client";

import { useEffect, useState } from "react";
import type { Activity } from "@/types";
import {
  COMPARISON_PAGE_SIZE,
  MISSING_VALUE,
  finiteNumber,
  formatDecimal,
  formatDuration,
  speedMpsToKmh,
} from "@/utils/activityComparison";

interface PickerFilters {
  q: string;
  since: string;
  until: string;
  minKm: string;
  maxKm: string;
  similarDistance: boolean;
}

const EMPTY_FILTERS: PickerFilters = {
  q: "",
  since: "",
  until: "",
  minKm: "",
  maxKm: "",
  similarDistance: false,
};

function apiUrl(path: string): string {
  return path;
}

export function ActivityComparisonPicker({
  referenceId,
  disabled,
  selectedIds,
  onSelect,
  onClose,
}: {
  referenceId: string;
  disabled: boolean;
  selectedIds: string[];
  onSelect: (activityId: string) => void;
  onClose: () => void;
}) {
  const [filters, setFilters] = useState<PickerFilters>(EMPTY_FILTERS);
  const [debouncedQ, setDebouncedQ] = useState("");
  const [page, setPage] = useState({ key: "", requested: 0, committed: 0 });
  const [retryNonce, setRetryNonce] = useState(0);
  const [rows, setRows] = useState<Activity[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [referenceDistanceM, setReferenceDistanceM] = useState<number | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/activities?activity_ids=${encodeURIComponent(referenceId)}`, { signal: controller.signal })
      .then(async (response) => (response.ok ? response.json() : []))
      .then((rows: Activity[]) => {
        const distance = finiteNumber(rows[0]?.distance);
        setReferenceDistanceM(distance);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [referenceId]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQ(filters.q.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [filters.q]);

  const filterKey = [
    debouncedQ,
    filters.since,
    filters.until,
    filters.minKm,
    filters.maxKm,
    String(filters.similarDistance),
    referenceId,
    filters.similarDistance ? String(referenceDistanceM) : "",
  ].join("|");
  const offset = page.key === filterKey ? page.requested : 0;
  const committedOffset = page.key === filterKey ? page.committed : 0;

  useEffect(() => {
    const requestId = { current: true };
    const controller = new AbortController();
    const params = new URLSearchParams({
      limit: String(COMPARISON_PAGE_SIZE),
      offset: String(offset),
      running: "true",
      exclude_activity_id: referenceId,
    });
    if (debouncedQ) params.set("q", debouncedQ);
    if (filters.since) params.set("since", filters.since);
    if (filters.until) params.set("until", filters.until);
    const similar = filters.similarDistance && referenceDistanceM !== null;
    const minKm = similar ? (referenceDistanceM * 0.9) / 1000 : Number(filters.minKm);
    const maxKm = similar ? (referenceDistanceM * 1.1) / 1000 : Number(filters.maxKm);
    if (similar || filters.minKm.trim() !== "") {
      if (Number.isFinite(minKm)) params.set("min_distance", String(minKm * 1000));
    }
    if (similar || filters.maxKm.trim() !== "") {
      if (Number.isFinite(maxKm)) params.set("max_distance", String(maxKm * 1000));
    }

    setLoading(true);
    setError(null);
    fetch(apiUrl(`/api/activities?${params.toString()}`), { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("Kunne ikke søke etter løpeturer");
        return response.json() as Promise<Activity[]>;
      })
      .then((data) => {
        if (!requestId.current) return;
        const next = Array.isArray(data) ? data : [];
        setRows((current) => (offset === 0 ? next : [...current, ...next]));
        setHasMore(next.length === COMPARISON_PAGE_SIZE);
        setPage({ key: filterKey, requested: offset, committed: offset });
      })
      .catch((reason: unknown) => {
        if (!requestId.current || controller.signal.aborted) return;
        setError(reason instanceof Error ? reason.message : "Kunne ikke søke etter løpeturer");
      })
      .finally(() => {
        if (requestId.current) setLoading(false);
      });

    return () => {
      requestId.current = false;
      controller.abort();
    };
  // committedOffset is read only when a request fails, so a successful page does not refetch.
  // referenceDistanceM is included in filterKey only while the similar-distance filter is active.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedQ, filterKey, filters.maxKm, filters.minKm, filters.similarDistance, filters.since, filters.until, offset, referenceId, retryNonce]);

  return (
    <div className="fixed inset-0 z-40 flex items-end justify-center bg-slate-900/40 p-3 sm:items-center" role="dialog" aria-modal="true" aria-labelledby="comparison-picker-heading">
      <div className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-xl bg-white p-4 shadow-lg">
        <div className="flex items-start justify-between gap-2">
          <h3 id="comparison-picker-heading" className="text-base font-semibold text-slate-900">Velg annen løpetur</h3>
          <button type="button" className="min-h-11 rounded-md border border-slate-300 px-3 text-sm" onClick={onClose}>Lukk</button>
        </div>
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          <label className="text-sm text-slate-700">
            Søk i aktivitetsnavn
            <input
              className="mt-1 min-h-11 w-full rounded-md border border-slate-300 px-2"
              value={filters.q}
              onChange={(event) => setFilters((current) => ({ ...current, q: event.target.value }))}
            />
          </label>
          <label className="text-sm text-slate-700">
            Fra dato
            <input
              type="date"
              className="mt-1 min-h-11 w-full rounded-md border border-slate-300 px-2"
              value={filters.since}
              onChange={(event) => setFilters((current) => ({ ...current, since: event.target.value }))}
            />
          </label>
          <label className="text-sm text-slate-700">
            Til dato
            <input
              type="date"
              className="mt-1 min-h-11 w-full rounded-md border border-slate-300 px-2"
              value={filters.until}
              onChange={(event) => setFilters((current) => ({ ...current, until: event.target.value }))}
            />
          </label>
          <label className="text-sm text-slate-700">
            Minimum distanse (km)
            <input
              inputMode="decimal"
              className="mt-1 min-h-11 w-full rounded-md border border-slate-300 px-2"
              value={filters.minKm}
              disabled={filters.similarDistance}
              onChange={(event) => setFilters((current) => ({ ...current, minKm: event.target.value }))}
            />
          </label>
          <label className="text-sm text-slate-700">
            Maksimum distanse (km)
            <input
              inputMode="decimal"
              className="mt-1 min-h-11 w-full rounded-md border border-slate-300 px-2"
              value={filters.maxKm}
              disabled={filters.similarDistance}
              onChange={(event) => setFilters((current) => ({ ...current, maxKm: event.target.value }))}
            />
          </label>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            className={`min-h-11 rounded-md border px-3 text-sm ${filters.similarDistance ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300"}`}
            aria-pressed={filters.similarDistance}
            disabled={referenceDistanceM === null}
            onClick={() => setFilters((current) => ({ ...current, similarDistance: !current.similarDistance }))}
          >
            Omtrent samme distanse
          </button>
          {filters.similarDistance ? (
            <button
              type="button"
              className="min-h-11 rounded-md border border-slate-300 px-3 text-sm"
              onClick={() => setFilters((current) => ({ ...current, similarDistance: false }))}
            >
              Fjern distansefilter
            </button>
          ) : null}
        </div>
        {disabled ? (
          <p className="mt-3 text-sm text-slate-600">Du kan sammenligne maksimalt fem økter, inkludert den åpne aktiviteten.</p>
        ) : null}
        {loading ? <p className="mt-3 text-sm text-slate-600" role="status">Søker…</p> : null}
        {error ? (
          <p className="mt-3 text-sm text-rose-800" role="alert">
            {error}
            <button
              type="button"
              className="ml-2 underline"
              onClick={() => setRetryNonce((current) => current + 1)}
            >
              Prøv igjen
            </button>
          </p>
        ) : null}
        <ul className="mt-3 space-y-2">
          {rows.map((row) => {
            const id = String(row.activityId);
            const selected = selectedIds.includes(id) || id === referenceId;
            const speed = speedMpsToKmh(finiteNumber(row.averageSpeed));
            const hr = finiteNumber(row.averageHR);
            return (
              <li key={id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 px-3 py-2 text-sm">
                <div>
                  <p className="font-medium text-slate-900">{row.activityName || `Aktivitet ${id}`}</p>
                  <p className="text-xs text-slate-600">
                    {row.startTimeLocal ? new Date(row.startTimeLocal).toLocaleDateString("nb-NO") : MISSING_VALUE}
                    {" · "}
                    {formatDecimal(finiteNumber(row.distance) === null ? null : (finiteNumber(row.distance) as number) / 1000, 2, " km")}
                    {" · "}
                    {formatDuration(finiteNumber(row.duration))}
                    {" · "}
                    {formatDecimal(speed, 1, " km/t")}
                    {" · "}
                    {hr === null ? MISSING_VALUE : `${Math.round(hr)} bpm`}
                  </p>
                </div>
                <button
                  type="button"
                  className="min-h-11 rounded-md border border-slate-300 px-3 text-sm font-medium"
                  disabled={disabled || selected}
                  onClick={() => onSelect(id)}
                >
                  {selected ? "Valgt" : "Velg"}
                </button>
              </li>
            );
          })}
        </ul>
        {hasMore ? (
          <button
            type="button"
            className="mt-3 min-h-11 rounded-md border border-slate-300 px-3 text-sm"
            disabled={loading || Boolean(error)}
            onClick={() => {
              if (loading || error) return;
              setPage({
                key: filterKey,
                requested: committedOffset + COMPARISON_PAGE_SIZE,
                committed: committedOffset,
              });
            }}
          >
            Vis flere
          </button>
        ) : null}
      </div>
    </div>
  );
}
