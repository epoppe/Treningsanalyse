"use client";

import Link from "next/link";
import { Suspense, useEffect, useMemo, useState } from "react";
import { parseEnum, useUrlState } from "@/hooks/useUrlState";
import { LoadingState } from "@/components/ui/PagePrimitives";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AnalysisEmpty, AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { AnalysisBasisPanel } from "@/components/quality/AnalysisBasisPanel";
import { ChangeExplanation, type ChangeExplanationPayload } from "@/components/changes/ChangeExplanation";
import { api } from "@/utils/api";
import { CLASSIFICATION_LABELS, CONFIDENCE_LABELS, WARNING_LABELS, formatNumber, formatPaceFromSpeed, formatSeconds } from "@/components/performance/performanceFormat";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { formatChartAxisDate } from "@/lib/chartFormatters";
import { ChartHoverGuide, useChartHover } from "@/components/charts/ChartHoverLabel";
import {
  DEFAULT_FILTERS,
  usePerformanceEndpoint,
  type PerformanceFilters,
} from "@/hooks/usePerformanceHistory";
import ProgressAtHrPanel from "@/components/performance/ProgressAtHrPanel";

const TABS = [
  ["overview", "Oversikt"],
  ["pulse", "Puls og hastighet"],
  ["durability", "Utholdenhet"],
  ["hills", "Motbakker"],
  ["distances", "Distanser"],
  ["routes", "Ruter og segmenter"],
  ["quality", "Datagrunnlag"],
] as const;

const HR_CHOICES = ["120", "130", "140", "145", "150", "155", "160", "165", "170"];
const SPEED_CHOICES = ["9", "10", "11", "12", "13", "14", "15"];
const PACE_CHOICES = ["5:00", "4:58", "4:45", "4:30", "4:15", "4:00"];

interface ResultBlock {
  current?: number | null;
  reference?: number | null;
  change?: number | null;
  changePct?: number | null;
  classification?: string;
  confidence?: string;
  valueKind?: string;
  unit?: string;
  interval?: { low: number; high: number } | null;
  insufficientText?: string | null;
  context?: { warnings?: string[]; temperatureGapC?: number | null };
  currentBasis?: { activities?: number; activityDays?: number; observations?: number };
  segmentBalance?: { sharedSegments?: number };
}

function formBasisPeriod(filters: PerformanceFilters): { start: string; end: string } | null {
  const iso = (value: Date) => {
    const month = String(value.getMonth() + 1).padStart(2, "0");
    const day = String(value.getDate()).padStart(2, "0");
    return `${value.getFullYear()}-${month}-${day}`;
  };
  const today = iso(new Date());
  if (filters.preset === "custom") {
    if (!filters.dateFrom || !filters.dateTo) return null;
    const starts = [filters.dateFrom, filters.referenceFrom].filter(Boolean).sort();
    const ends = [filters.dateTo, filters.referenceTo].filter(Boolean).sort();
    return { start: starts[0], end: ends[ends.length - 1] };
  }
  const end = filters.asOf || today;
  const endDate = new Date(`${end}T12:00:00`);
  const startDate = new Date(endDate);
  if (filters.preset === "calendar_year") {
    startDate.setFullYear(endDate.getFullYear() - 1, 0, 1);
  } else if (filters.preset === "year_ago") {
    startDate.setFullYear(endDate.getFullYear() - 1);
    startDate.setDate(startDate.getDate() - 89);
  } else {
    const days = Number(filters.preset) || 90;
    startDate.setDate(startDate.getDate() - (days * 2 - 1));
  }
  return { start: iso(startDate), end };
}

function FormutviklingInner() {
  const { get, replaceParams, pushParams } = useUrlState();
  const tab = parseEnum(get("tab"), TABS.map(([id]) => id), "overview");
  const [filters, setFilters] = useState<PerformanceFilters>(() => ({
    ...DEFAULT_FILTERS,
    preset: get("period") || DEFAULT_FILTERS.preset,
    targetHr: get("targetHr") || DEFAULT_FILTERS.targetHr,
    targetSpeed: get("speed") || get("targetSpeed") || DEFAULT_FILTERS.targetSpeed,
    dateFrom: get("dateFrom") || "",
    dateTo: get("dateTo") || "",
    segmentId: get("segmentId") || "",
    routeId: get("routeId") || "",
    distanceM: get("distance") || DEFAULT_FILTERS.distanceM,
  }));
  const quality = usePerformanceEndpoint<{ latestObservationDate?: string | null; segmentObservations?: number; activityDays?: number; byYear?: Record<string, number>; exclusionCounts?: Record<string, number> }>("data-quality", filters);
  const [formChange, setFormChange] = useState<ChangeExplanationPayload | null>(null);
  useEffect(() => {
    let cancelled = false;
    api.getRecentChanges({ result_type: "form_development" }).then((payload: { rows?: ChangeExplanationPayload[] }) => {
      const period = `${filters.preset}d`;
      const match = (payload.rows || []).find((row) => !row.period || row.period === period || row.period === filters.preset);
      if (!cancelled) setFormChange(match || null);
    }).catch(() => {
      if (!cancelled) setFormChange(null);
    });
    return () => {
      cancelled = true;
    };
  }, [filters.preset, filters.dateFrom, filters.dateTo]);
  const overview = usePerformanceEndpoint<{
    summary?: string;
    periods?: Record<string, string>;
    dimensions?: Array<Record<string, string | number | null>>;
    fixedHr?: ResultBlock;
    historicalPeak?: { peak?: { start: string; end: string; value: number; selectionNote?: string } | null; current?: number | null; confidence?: string };
    sharedDataNote?: string;
  }>("overview", filters, tab === "overview");
  const fixedHr = usePerformanceEndpoint<{ result?: ResultBlock; points?: Array<{ date: string; value: number }>; trend?: Array<{ date: string; value: number | null; breakBefore?: boolean }>; paceChangeSecondsPerKm?: number | null; summary?: string }>("fixed-hr", filters, tab === "pulse" || tab === "overview");
  const fixedSpeed = usePerformanceEndpoint<{ result?: ResultBlock; points?: Array<{ date: string; value: number }> }>("fixed-speed", filters, tab === "pulse");
  const intensity = usePerformanceEndpoint<{ current?: { points: Array<{ speedKmh: number; hr: number }> }; reference?: { points: Array<{ speedKmh: number; hr: number }> }; overlap?: { missing?: boolean }; zonesNote?: string }>("intensity-profile", filters, tab === "pulse");
  const durability = usePerformanceEndpoint<{ current?: Array<Record<string, number | string | null>>; historical?: { changeBpm?: number; explainedByLowerPriorIntensity?: boolean } | null; withinActivity?: { medianHrChangeBpm?: number | null; pairs?: number }; cardiacDriftNote?: string; insufficientText?: string | null }>("durability", filters, tab === "durability");
  const hills = usePerformanceEndpoint<{ result?: ResultBlock; vamCurrent?: number | null; vamReference?: number | null; gradeBands?: Array<Record<string, number | string | null>>; note?: string }>("hills", filters, tab === "hills");
  const distances = usePerformanceEndpoint<{ result?: ResultBlock; bestCurrentSeconds?: number | null; startTypeNote?: string; distanceM?: number }>("distances", filters, tab === "distances");
  const observations = usePerformanceEndpoint<{ total?: number; observations?: Array<Record<string, string | number | boolean | string[] | null>> }>("observations", filters, tab === "routes" || tab === "quality");

  useEffect(() => {
    const latest = quality.data?.latestObservationDate;
    if (latest && !filters.asOf) {
      setFilters((current) => ({ ...current, asOf: latest }));
    }
  }, [quality.data?.latestObservationDate, filters.asOf]);

  const activeFilters = useMemo(
    () => Object.entries(filters).filter(([key, value]) => value && value !== DEFAULT_FILTERS[key as keyof PerformanceFilters]),
    [filters],
  );

  const update = (patch: Partial<PerformanceFilters>) => {
    setFilters((current) => ({ ...current, ...patch }));
    replaceParams({
      period: patch.preset ?? undefined,
      targetHr: patch.targetHr ?? undefined,
      speed: patch.targetSpeed ?? undefined,
      dateFrom: patch.dateFrom ?? undefined,
      dateTo: patch.dateTo ?? undefined,
      segmentId: patch.segmentId ?? undefined,
      routeId: patch.routeId ?? undefined,
      distance: patch.distanceM ?? undefined,
    });
  };

  return (
    <div className="mx-auto max-w-6xl space-y-4 px-3 py-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs text-slate-500">
            <Link href="/analyse" className="underline">Analyse</Link>
          </p>
          <h2 className="text-xl font-semibold text-slate-900">Formutvikling</h2>
          <p className="text-sm text-slate-600">Historisk prestasjon på sammenlignbare ruter og segmenter.</p>
          <p className="text-sm text-slate-600">Observert utvikling vises. Temperaturjustert, terrengjustert og fullt justert utvikling krever en validert modell.</p>
          <div className="mt-2 flex flex-wrap gap-2 text-sm">
            {["Observert", "Temperaturjustert", "Terrengjustert", "Fullt justert"].map((label) => (
              <span key={label} className={`rounded px-2 py-1 ${label === "Observert" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-600"}`}>{label}</span>
            ))}
          </div>
        </div>
        <button type="button" className="rounded border border-slate-300 px-3 py-1.5 text-sm" onClick={() => { setFilters({ ...DEFAULT_FILTERS, asOf: quality.data?.latestObservationDate || "" }); replaceParams({ tab: null, period: null, targetHr: null, speed: null, dateFrom: null, dateTo: null, segmentId: null, routeId: null, distance: null }); }}>
          Nullstill filtre
        </button>
      </div>
      <ChangeExplanation change={formChange} />

      <section className="grid gap-2 rounded-lg border border-slate-200 bg-white p-3 md:grid-cols-4">
        <label className="text-xs text-slate-600">Periode
          <select className="mt-1 w-full rounded border px-2 py-1 text-sm" value={filters.preset} onChange={(event) => update({ preset: event.target.value })}>
            <option value="28">Siste 28 mot foregående 28</option>
            <option value="42">Siste 42 mot foregående 42</option>
            <option value="90">Siste 90 mot foregående 90</option>
            <option value="180">Siste 180 mot foregående 180</option>
            <option value="365">Siste 365 mot foregående 365</option>
            <option value="year_ago">Samme periode i fjor</option>
            <option value="calendar_year">Kalenderår mot kalenderår</option>
            <option value="custom">Egendefinert</option>
          </select>
        </label>
        <label className="text-xs text-slate-600">Analysedato
          <input className="mt-1 w-full rounded border px-2 py-1 text-sm" type="date" value={filters.asOf} onChange={(event) => update({ asOf: event.target.value })} />
        </label>
        <label className="text-xs text-slate-600">Fast puls
          <span className="ml-1 inline-flex"><InfoTooltip metric="performance_speed_at_hr" /></span>
          <input className="mt-1 w-full rounded border px-2 py-1 text-sm" list="hr-choices" value={filters.targetHr} onChange={(event) => update({ targetHr: event.target.value })} />
          <datalist id="hr-choices">{HR_CHOICES.map((value) => <option key={value} value={value} />)}</datalist>
        </label>
        <label className="text-xs text-slate-600">Fast hastighet km/t
          <span className="ml-1 inline-flex"><InfoTooltip metric="performance_hr_at_speed" /></span>
          <input className="mt-1 w-full rounded border px-2 py-1 text-sm" list="speed-choices" value={filters.targetSpeed} onChange={(event) => update({ targetSpeed: event.target.value, targetPace: "" })} />
          <datalist id="speed-choices">{SPEED_CHOICES.map((value) => <option key={value} value={value} />)}</datalist>
        </label>
        <label className="text-xs text-slate-600">Tempo
          <select className="mt-1 w-full rounded border px-2 py-1 text-sm" value={filters.targetPace} onChange={(event) => update({ targetPace: event.target.value })}>
            <option value="">Ikke valgt</option>
            {PACE_CHOICES.map((value) => <option key={value} value={value}>{value} /km</option>)}
          </select>
        </label>
        <label className="text-xs text-slate-600">Metode
          <select className="mt-1 w-full rounded border px-2 py-1 text-sm" value={filters.method} onChange={(event) => update({ method: event.target.value })}>
            <option value="direct">Direkte observasjoner</option>
            <option value="modeled">Modellestimert</option>
          </select>
        </label>
        <label className="text-xs text-slate-600">Segment-id
          <input className="mt-1 w-full rounded border px-2 py-1 text-sm" value={filters.segmentId} onChange={(event) => update({ segmentId: event.target.value })} />
        </label>
        <label className="text-xs text-slate-600">Distanse
          <select className="mt-1 w-full rounded border px-2 py-1 text-sm" value={filters.distanceM} onChange={(event) => update({ distanceM: event.target.value })}>
            {[200, 400, 600, 800, 1000, 1500, 3000, 5000, 10000].map((value) => <option key={value} value={String(value)}>{value} m</option>)}
          </select>
        </label>
        {filters.preset === "custom" ? (
          <>
            <label className="text-xs text-slate-600">Fra<input className="mt-1 w-full rounded border px-2 py-1 text-sm" type="date" value={filters.dateFrom} onChange={(event) => update({ dateFrom: event.target.value })} /></label>
            <label className="text-xs text-slate-600">Til<input className="mt-1 w-full rounded border px-2 py-1 text-sm" type="date" value={filters.dateTo} onChange={(event) => update({ dateTo: event.target.value })} /></label>
            <label className="text-xs text-slate-600">Referanse fra<input className="mt-1 w-full rounded border px-2 py-1 text-sm" type="date" value={filters.referenceFrom} onChange={(event) => update({ referenceFrom: event.target.value })} /></label>
            <label className="text-xs text-slate-600">Referanse til<input className="mt-1 w-full rounded border px-2 py-1 text-sm" type="date" value={filters.referenceTo} onChange={(event) => update({ referenceTo: event.target.value })} /></label>
          </>
        ) : null}
      </section>

      <ProgressAtHrPanel asOf={filters.asOf} />

      {formBasisPeriod(filters) ? (
        <AnalysisBasisPanel analysis="form" startDate={formBasisPeriod(filters)?.start} endDate={formBasisPeriod(filters)?.end} />
      ) : null}

      {activeFilters.length ? (
        <p className="text-xs text-slate-600">Aktive filtre: {activeFilters.map(([key, value]) => `${key}=${value}`).join(", ")}</p>
      ) : (
        <p className="text-xs text-slate-500">Standard: siste 90 dager mot foregående 90 dager, 145 bpm og 12 km/t.</p>
      )}

      <div className="flex flex-wrap gap-1" role="tablist">
        {TABS.map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} className={`rounded px-3 py-1.5 text-sm ${tab === id ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`} onClick={() => pushParams({ tab: id === "overview" ? null : id })}>
            {label}
          </button>
        ))}
      </div>

      {tab === "overview" ? (
        <OverviewPanel loading={overview.isLoading} error={overview.isError} data={overview.data} onRetry={() => overview.refetch()} />
      ) : null}
      {tab === "pulse" ? (
        <PulsePanel hr={fixedHr.data} speed={fixedSpeed.data} intensity={intensity.data} loading={fixedHr.isLoading} error={fixedHr.isError} />
      ) : null}
      {tab === "durability" ? <DurabilityPanel data={durability.data} loading={durability.isLoading} error={durability.isError} grouping={filters.grouping} onGrouping={(grouping) => update({ grouping })} /> : null}
      {tab === "hills" ? <HillsPanel data={hills.data} loading={hills.isLoading} error={hills.isError} /> : null}
      {tab === "distances" ? <DistancePanel data={distances.data} loading={distances.isLoading} error={distances.isError} /> : null}
      {tab === "routes" || tab === "quality" ? <ObservationPanel data={observations.data} quality={quality.data} loading={observations.isLoading} error={observations.isError} showQuality={tab === "quality"} /> : null}
    </div>
  );
}

export default function FormutviklingPage() {
  return (
    <Suspense fallback={<LoadingState label="Laster formutvikling…" />}>
      <FormutviklingInner />
    </Suspense>
  );
}

function OverviewPanel({ loading, error, data, onRetry }: { loading: boolean; error: boolean; data?: { summary?: string; periods?: Record<string, string>; dimensions?: Array<Record<string, string | number | null>>; fixedHr?: ResultBlock; historicalPeak?: { peak?: { start: string; end: string; value: number; selectionNote?: string } | null; current?: number | null }; sharedDataNote?: string }; onRetry: () => void }) {
  if (loading) return <AnalysisSkeleton className="h-40" />;
  if (error) return <AnalysisError title="Formutvikling feilet" onRetry={onRetry} />;
  if (!data) return <AnalysisEmpty title="Ingen formdata" />;
  return (
    <div className="space-y-3">
      <p className="rounded-lg border border-slate-200 bg-white p-3 text-sm text-slate-800">{data.summary}</p>
      {data.periods ? <p className="text-xs text-slate-500">{data.periods.currentFrom}–{data.periods.currentTo} mot {data.periods.referenceFrom}–{data.periods.referenceTo}</p> : null}
      <ResultCard title="Hastighet ved fast puls" metric="performance_speed_at_hr" result={data.fixedHr} pace />
      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="min-w-full text-left text-sm">
          <thead><tr className="border-b text-xs text-slate-500"><th className="px-3 py-2">Dimensjon</th><th>Nå</th><th>Referanse</th><th>Endring</th><th>Utvikling</th><th>Konfidens</th></tr></thead>
          <tbody>
            {(data.dimensions || []).map((row) => (
              <tr key={String(row.id)} className="border-b border-slate-100">
                <td className="px-3 py-2">{row.label}</td>
                <td>{row.id === "short" || row.id === "hills" ? formatSeconds(typeof row.current === "number" ? row.current : null) : formatNumber(typeof row.current === "number" ? row.current : null)}</td>
                <td>{row.id === "short" || row.id === "hills" ? formatSeconds(typeof row.reference === "number" ? row.reference : null) : formatNumber(typeof row.reference === "number" ? row.reference : null)}</td>
                <td>{row.id === "short" || row.id === "hills" ? formatSeconds(typeof row.change === "number" ? row.change : null) : formatNumber(typeof row.change === "number" ? row.change : null)}</td>
                <td>{CLASSIFICATION_LABELS[String(row.classification)] || row.classification}</td>
                <td>{CONFIDENCE_LABELS[String(row.confidence)] || row.confidence}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-slate-500">{data.sharedDataNote}</p>
      <section className="rounded-lg border border-slate-200 bg-white p-3">
        <h2 className="flex items-center gap-1 text-sm font-medium">Historisk toppnivå <InfoTooltip metric="performance_peak" /></h2>
        {data.historicalPeak?.peak ? (
          <p className="mt-1 text-sm">{data.historicalPeak.peak.start}–{data.historicalPeak.peak.end}: {formatNumber(data.historicalPeak.peak.value)} km/t. Nå {formatNumber(data.historicalPeak.current)} km/t. {data.historicalPeak.peak.selectionNote}</p>
        ) : (
          <p className="mt-1 text-sm text-slate-600">For få sammenlignbare aktiviteter til å beregne en pålitelig utvikling.</p>
        )}
      </section>
    </div>
  );
}

function ResultCard({ title, metric, result, pace = false, time = false }: { title: string; metric: string; result?: ResultBlock; pace?: boolean; time?: boolean }) {
  if (!result) return null;
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-3">
      <h2 className="flex items-center gap-1 text-sm font-medium">{title} <InfoTooltip metric={metric} /> <InfoTooltip metric="performance_confidence" /> <InfoTooltip metric="performance_interval" /></h2>
      {result.confidence === "INSUFFICIENT" ? <p className="mt-2 text-sm">{result.insufficientText}</p> : (
        <p className="mt-2 text-sm">
          Nå {time ? formatSeconds(result.current) : pace ? formatPaceFromSpeed(result.current) : formatNumber(result.current)} · referanse {time ? formatSeconds(result.reference) : pace ? formatPaceFromSpeed(result.reference) : formatNumber(result.reference)} · endring {formatNumber(result.changePct)} % · {result.valueKind === "modeled" ? "modellestimert" : "observert"} · {CLASSIFICATION_LABELS[result.classification || ""] || result.classification}
        </p>
      )}
      {result.interval ? <p className="text-xs text-slate-500">Usikkerhetsintervall {formatNumber(result.interval.low)} til {formatNumber(result.interval.high)}</p> : null}
      {result.context?.warnings?.length ? <p className="text-xs text-amber-800">Advarsler: {result.context.warnings.map((warning) => WARNING_LABELS[warning] || warning).join(", ")}</p> : null}
    </section>
  );
}

function periodRangeLabel(from?: string, to?: string): string | null {
  if (!from || !to) return null;
  return `${formatChartAxisDate(from, "dayMonthYear")}–${formatChartAxisDate(to, "dayMonthYear")}`;
}

function PulsePanel({ hr, speed, intensity, loading, error }: { hr?: { result?: ResultBlock; points?: Array<{ date: string; value: number }>; summary?: string }; speed?: { result?: ResultBlock; points?: Array<{ date: string; value: number }> }; intensity?: { current?: { from?: string; to?: string; points: Array<{ speedKmh: number; hr: number }> }; reference?: { from?: string; to?: string; points: Array<{ speedKmh: number; hr: number }> }; overlap?: { missing?: boolean }; zonesNote?: string }; loading: boolean; error: boolean }) {
  if (loading) return <AnalysisSkeleton className="h-40" />;
  if (error) return <AnalysisError title="Puls og hastighet feilet" />;
  const hrPoints = hr?.points || [];
  const speedPoints = speed?.points || [];
  const referencePeriod = periodRangeLabel(intensity?.reference?.from, intensity?.reference?.to);
  const currentPeriod = periodRangeLabel(intensity?.current?.from, intensity?.current?.to);
  return (
    <div className="space-y-3">
      {hr?.summary ? <p className="text-sm">{hr.summary}</p> : null}
      <ResultCard title="Hastighet ved fast puls" metric="performance_speed_at_hr" result={hr?.result} pace />
      <Chart title="Hastighet ved fast puls" data={hrPoints} yLabel="km/t" />
      <ResultCard title="Puls ved fast hastighet" metric="performance_hr_at_speed" result={speed?.result} />
      <Chart title="Puls ved fast hastighet" data={speedPoints} yLabel="bpm" />
      <section className="rounded-lg border border-slate-200 bg-white p-3">
        <h2 className="text-sm font-medium">Intensitetsprofil</h2>
        {intensity?.overlap?.missing ? <p className="text-xs text-amber-800">Periodene har ikke overlappende hastighetsområde.</p> : null}
        <p className="text-xs text-slate-500">{intensity?.zonesNote}</p>
        {referencePeriod && currentPeriod ? (
          <p className="mt-1 text-xs text-slate-600">
            Blå punkter: referanseperioden {referencePeriod}. Røde punkter: nåværende periode {currentPeriod}.
          </p>
        ) : null}
        <div className="h-72">
          <ResponsiveContainer>
            <ScatterChart>
              <CartesianGrid />
              <XAxis dataKey="speedKmh" name="km/t" type="number" />
              <YAxis dataKey="hr" name="bpm" type="number" />
              <Tooltip />
              <Legend />
              <Scatter data={intensity?.reference?.points || []} fill="#2563eb" name={referencePeriod ? `Referanse ${referencePeriod}` : "Referanse"} />
              <Scatter data={intensity?.current?.points || []} fill="#dc2626" name={currentPeriod ? `Nå ${currentPeriod}` : "Nå"} />
            </ScatterChart>
          </ResponsiveContainer>
        </div>
      </section>
    </div>
  );
}

function Chart({ title, data, yLabel }: { title: string; data: Array<{ date: string; value: number }>; yLabel: string }) {
  const { hoverKey, clearHover, onMouseMove } = useChartHover();
  if (!data.length) return <AnalysisEmpty title={title} description="For få sammenlignbare aktiviteter til å beregne en pålitelig utvikling." />;
  const hoverRow = hoverKey ? data.find((item) => item.date === hoverKey) : undefined;
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-3">
      <h2 className="text-sm font-medium">{title}</h2>
      <div className="h-64" onMouseLeave={clearHover}>
        <ResponsiveContainer>
          <LineChart data={data} onMouseMove={onMouseMove}>
            <CartesianGrid />
            <XAxis dataKey="date" />
            <YAxis label={{ value: yLabel, angle: -90, position: "insideLeft" }} />
            <Tooltip />
            <Line type="monotone" dataKey="value" stroke="#0f172a" dot />
            <ChartHoverGuide
              hoverKey={hoverKey}
              plotLeft={56}
              lines={hoverRow ? [
                { text: formatChartAxisDate(hoverRow.date, "dayMonthYear"), color: "#0f172a" },
                { text: `${title}: ${formatNumber(hoverRow.value, yLabel === "km/t" ? 2 : 0)} ${yLabel}`, color: "#0f172a" },
              ] : []}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function DurabilityPanel({ data, loading, error, grouping, onGrouping }: { data?: { current?: Array<Record<string, number | string | null>>; historical?: { changeBpm?: number; explainedByLowerPriorIntensity?: boolean } | null; withinActivity?: { medianHrChangeBpm?: number | null; pairs?: number }; cardiacDriftNote?: string; insufficientText?: string | null }; loading: boolean; error: boolean; grouping: string; onGrouping: (value: string) => void }) {
  if (loading) return <AnalysisSkeleton className="h-40" />;
  if (error) return <AnalysisError title="Durability feilet" />;
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <h2 className="flex items-center gap-1 text-sm font-medium">Durability <InfoTooltip metric="performance_durability" /></h2>
        <select className="rounded border px-2 py-1 text-sm" value={grouping} onChange={(event) => onGrouping(event.target.value)}>
          <option value="distance">Etter distanse</option>
          <option value="time">Etter tid</option>
        </select>
      </div>
      {data?.insufficientText ? <p className="text-sm">{data.insufficientText}</p> : null}
      <p className="text-xs text-slate-500">{data?.cardiacDriftNote}</p>
      {data?.historical?.explainedByLowerPriorIntensity ? <p className="text-sm text-amber-800">Lavere tidligere intensitet kan forklare den senere prestasjonen.</p> : null}
      <p className="text-sm">Innen samme aktivitet: {formatNumber(data?.withinActivity?.medianHrChangeBpm)} bpm over {data?.withinActivity?.pairs ?? 0} par.</p>
      <table className="min-w-full rounded-lg border bg-white text-left text-sm">
        <thead><tr className="border-b text-xs text-slate-500"><th className="px-3 py-2">Gruppe</th><th>Puls</th><th>Hastighet</th><th>Aktiviteter</th></tr></thead>
        <tbody>
          {(data?.current || []).map((row) => (
            <tr key={String(row.band)} className="border-b"><td className="px-3 py-2">{row.band}</td><td>{formatNumber(typeof row.hrAtSpeed === "number" ? row.hrAtSpeed : null)}</td><td>{formatNumber(typeof row.speedAtHr === "number" ? row.speedAtHr : null)}</td><td>{row.activities}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function HillsPanel({ data, loading, error }: { data?: { result?: ResultBlock; vamCurrent?: number | null; vamReference?: number | null; gradeBands?: Array<Record<string, number | string | null>>; note?: string }; loading: boolean; error: boolean }) {
  if (loading) return <AnalysisSkeleton className="h-40" />;
  if (error) return <AnalysisError title="Motbakker feilet" />;
  return (
    <div className="space-y-3">
      <ResultCard title="Segmenttid i motbakke" metric="performance_speed_at_hr" result={data?.result} time />
      <p className="text-sm">VAM nå {formatNumber(data?.vamCurrent, 0)} m/t · referanse {formatNumber(data?.vamReference, 0)} m/t</p>
      <p className="text-xs text-slate-500">{data?.note}</p>
      <ul className="text-sm">{(data?.gradeBands || []).map((band) => <li key={String(band.band)}>{band.band}: {band.observations} observasjoner, VAM {formatNumber(typeof band.medianVam === "number" ? band.medianVam : null, 0)}</li>)}</ul>
    </div>
  );
}

function DistancePanel({ data, loading, error }: { data?: { result?: ResultBlock; bestCurrentSeconds?: number | null; startTypeNote?: string; distanceM?: number }; loading: boolean; error: boolean }) {
  if (loading) return <AnalysisSkeleton className="h-40" />;
  if (error) return <AnalysisError title="Distanser feilet" />;
  return (
    <div className="space-y-3">
      <ResultCard title={`${data?.distanceM || 600} m`} metric="performance_distance" result={data?.result} time />
      <p className="text-sm">Beste observerte tid i perioden: {formatSeconds(data?.bestCurrentSeconds)}</p>
      <p className="text-xs text-slate-500">{data?.startTypeNote}</p>
    </div>
  );
}

function ObservationPanel({ data, quality, loading, error, showQuality }: { data?: { total?: number; observations?: Array<Record<string, string | number | boolean | string[] | null>> }; quality?: { segmentObservations?: number; activityDays?: number; byYear?: Record<string, number>; exclusionCounts?: Record<string, number> }; loading: boolean; error: boolean; showQuality: boolean }) {
  if (loading) return <AnalysisSkeleton className="h-40" />;
  if (error) return <AnalysisError title="Observasjoner feilet" />;
  return (
    <div className="space-y-3">
      {showQuality ? (
        <section className="rounded-lg border bg-white p-3 text-sm">
          <p>Segmentobservasjoner: {quality?.segmentObservations ?? "–"}</p>
          <p>Aktivitetsdager: {quality?.activityDays ?? "–"}</p>
          <p>Per år: {quality?.byYear ? Object.entries(quality.byYear).map(([year, count]) => `${year}: ${count}`).join(", ") : "–"}</p>
        </section>
      ) : null}
      <p className="text-xs text-slate-500">{data?.total ?? 0} observasjoner i valgte perioder. Åpne aktiviteten for detaljer.</p>
      <table className="min-w-full rounded-lg border bg-white text-left text-sm">
        <thead><tr className="border-b text-xs text-slate-500"><th className="px-3 py-2">Dato</th><th>Segment</th><th>Puls</th><th>Fart</th><th>Kvalitet</th></tr></thead>
        <tbody>
          {(data?.observations || []).map((row) => (
            <tr key={String(row.observationId)} className="border-b">
              <td className="px-3 py-2">{row.activityDate}</td>
              <td>{row.segmentName || "–"}</td>
              <td>{formatNumber(typeof row.averageHr === "number" ? row.averageHr : null)}</td>
              <td>{formatPaceFromSpeed(typeof row.speedKmh === "number" ? row.speedKmh : null)}</td>
              <td>{row.included ? "Inkludert" : Array.isArray(row.exclusionReasons) ? row.exclusionReasons.join(", ") : "Ekskludert"} {row.activityId ? <><Link className="underline" href={`/activities/${row.activityId}`}>Åpne</Link>{" "}<Link className="underline" href={`/avspilling/${row.activityId}`}>Spill av</Link></> : null}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
