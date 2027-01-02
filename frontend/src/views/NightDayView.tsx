"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartHoverLabel } from "@/components/charts/ChartHoverLabel";
import { useHealthTimeline } from "@/hooks/useHealthTimeline";
import { AnalysisBasisPanel } from "@/components/quality/AnalysisBasisPanel";
import { SleepExtrasPanel } from "@/components/garmin/SleepExtrasPanel";
import {
  STATUS_LABEL,
  formatLocalClock,
  formatMaybe,
  nearestSample,
  nightDayHref,
  splitOnGaps,
  type TimelinePoint,
  type TimelineTrack,
} from "@/lib/nightDay";

const NIGHT_DEFAULT = ["sleep_stages", "heart_rate", "hrv"];
const DAY_DEFAULT = ["heart_rate", "stress", "body_battery", "activities"];
const NIGHT_OPTIONAL = [
  { id: "respiration", label: "Respirasjon" },
  { id: "spo2", label: "SpO₂" },
];
const DAY_OPTIONAL = [
  { id: "steps", label: "Skritt" },
  { id: "respiration", label: "Respirasjon" },
  { id: "spo2", label: "SpO₂" },
  { id: "sleep_stages", label: "Søvnperioder" },
];
const PRIMARY_TRACKS = new Set(["sleep_stages", "heart_rate"]);

const TRACK_LABEL: Record<string, string> = {
  sleep_stages: "Søvnforløp",
  heart_rate: "Puls",
  hrv: "Nattlige HRV-målinger",
  respiration: "Respirasjon",
  spo2: "SpO₂",
  stress: "Stress",
  body_battery: "Body Battery",
  steps: "Skritt",
  activities: "Aktivitet",
};

const UNIT_LABEL: Record<string, string> = {
  stage: "fase",
  bpm: "slag/min",
  ms: "ms",
  breaths_per_minute: "pust/min",
  percent: "%",
  score_0_100: "0–100",
  steps: "skritt",
  interval: "tidsrom",
};

const STAGE_LABEL: Record<string, string> = {
  DEEP: "Dyp",
  LIGHT: "Lett",
  REM: "REM",
  AWAKE: "Våken",
  UNKNOWN: "Ukjent",
};

const STAGE_COLOR: Record<string, string> = {
  DEEP: "#1d4ed8",
  LIGHT: "#38bdf8",
  REM: "#7c3aed",
  AWAKE: "#f97316",
  UNKNOWN: "#94a3b8",
};

function todayInZone(timeZone: string) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

function shiftDate(day: string, delta: number) {
  const stamp = new Date(`${day}T12:00:00Z`);
  stamp.setUTCDate(stamp.getUTCDate() + delta);
  return stamp.toISOString().slice(0, 10);
}

function formatLocalStamp(value: string, timeZone: string) {
  const stamp = Date.parse(value);
  if (Number.isNaN(stamp)) return value;
  return new Intl.DateTimeFormat("nb-NO", {
    timeZone,
    dateStyle: "short",
    timeStyle: "short",
  }).format(new Date(stamp));
}

function seriesWithGaps(points: TimelinePoint[], gapMs: number) {
  const rows: Array<{ t: number; v: number | null }> = [];
  splitOnGaps(points, gapMs).forEach((segment, index) => {
    if (index > 0) rows.push({ t: segment[0].t, v: null });
    segment.forEach((point) => rows.push(point));
  });
  return rows;
}

export default function NightDayView({ mode }: { mode: "night" | "day" }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const requestedZone = searchParams.get("sone") || "";
  const displayZone = requestedZone || "Europe/Oslo";
  const date = searchParams.get("date") || todayInZone(displayZone);
  const optional = mode === "night" ? NIGHT_OPTIONAL : DAY_OPTIONAL;
  const defaults = mode === "night" ? NIGHT_DEFAULT : DAY_DEFAULT;
  const selectedOptional = (searchParams.get("spor") || "").split(",").filter(Boolean);
  const tracks = [...defaults, ...selectedOptional.filter((item) => optional.some((option) => option.id === item))];
  const query = useHealthTimeline(mode, date, requestedZone, tracks);
  const [cursor, setCursor] = useState<number | null>(null);
  const [zoom, setZoom] = useState<{ start: number; end: number } | null>(null);
  const [showMore, setShowMore] = useState(false);

  useEffect(() => {
    setCursor(null);
    setZoom(null);
  }, [date, mode]);

  useEffect(() => {
    if (searchParams.get("date")) return;
    const params = new URLSearchParams(searchParams.toString());
    params.set("visning", mode === "night" ? "natt" : "dogn");
    params.set("date", date);
    router.replace(`/analyse/restitusjon?${params.toString()}`);
  }, [date, mode, router, searchParams]);

  const writeUrl = (nextDate: string, nextTracks: string[]) => {
    const params = new URLSearchParams(searchParams.toString());
    params.set("visning", mode === "night" ? "natt" : "dogn");
    params.set("date", nextDate);
    if (nextTracks.length) params.set("spor", nextTracks.join(","));
    else params.delete("spor");
    router.push(`/analyse/restitusjon?${params.toString()}`);
  };

  const data = query.data && query.data.date === date && query.data.mode === mode ? query.data : undefined;
  const timeZone = data?.timezone || displayZone;
  const windowStart = data ? Date.parse(data.window.start_utc) : 0;
  const windowEnd = data ? Date.parse(data.window.end_utc) : 0;
  const visibleStart = zoom?.start ?? windowStart;
  const visibleEnd = zoom?.end ?? windowEnd;
  const failed = data?.tracks.filter((track) => track.status === "read_error") || [];

  return (
    <div className="space-y-4 overflow-x-hidden">
      <header className="space-y-1">
        <h2 className="text-xl font-semibold text-slate-900">{mode === "night" ? "Natt" : "Døgn"}</h2>
        <p className="text-sm text-slate-600">
          {mode === "night"
            ? "Natten er datert etter oppvåkningsdagen. Søvnforløpet er hovedsporet."
            : "Døgnet følger lokal kalenderdato. Kurver med ulike enheter har egne skalaer."}
        </p>
      </header>

      <div className="flex flex-wrap items-end gap-2">
        <button type="button" className="rounded border px-3 py-2 text-sm" onClick={() => writeUrl(shiftDate(date, -1), selectedOptional)}>
          Forrige
        </button>
        <label className="text-sm">
          Dato
          <input
            className="ml-2 rounded border px-2 py-1"
            type="date"
            value={date}
            onChange={(event) => writeUrl(event.target.value, selectedOptional)}
          />
        </label>
        <button type="button" className="rounded border px-3 py-2 text-sm" onClick={() => writeUrl(shiftDate(date, 1), selectedOptional)}>
          Neste
        </button>
        <Link className="rounded border px-3 py-2 text-sm" href={nightDayHref(mode === "night" ? "day" : "night", date)}>
          {mode === "night" ? "Se døgn" : "Se natt"}
        </Link>
        {zoom ? (
          <button type="button" className="rounded border px-3 py-2 text-sm" onClick={() => setZoom(null)}>
            Vis hele {mode === "night" ? "natten" : "døgnet"}
          </button>
        ) : null}
      </div>

      <fieldset className="flex flex-wrap gap-3 text-sm">
        <legend className="sr-only">Valgfrie spor</legend>
        {optional.map((item) => (
          <label key={item.id} className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={selectedOptional.includes(item.id)}
              onChange={(event) => {
                const next = event.target.checked
                  ? [...selectedOptional, item.id]
                  : selectedOptional.filter((value) => value !== item.id);
                writeUrl(date, next);
              }}
            />
            {item.label}
          </label>
        ))}
      </fieldset>

      <button type="button" className="rounded border px-3 py-2 text-sm md:hidden" onClick={() => setShowMore((value) => !value)}>
        {showMore ? "Skjul øvrige spor" : "Vis øvrige spor"}
      </button>

      {query.isLoading ? <p className="text-sm text-slate-600">Laster lokal {mode === "night" ? "natt" : "døgn"}visning…</p> : null}
      {query.isError ? <p className="text-sm text-red-700">Kunne ikke lese den lokale visningen.</p> : null}
      {failed.length ? <p className="text-sm text-amber-800">Noen spor kunne ikke leses. De andre vises likevel.</p> : null}
      <AnalysisBasisPanel analysis={mode === "night" ? "night" : "day"} date={date} />
      {mode === "night" ? <SleepExtrasPanel date={date} /> : null}

      {data ? (
        <>
          <section className="rounded-lg border border-slate-200 p-3 text-sm text-slate-700">
            <p>
              {mode === "night" ? "Oppvåkningsdato" : "Kalenderdato"} {data.date}. Tidsrom{" "}
              {formatLocalStamp(data.window.start_utc, timeZone)} – {formatLocalStamp(data.window.end_utc, timeZone)}.
              Varighet {Math.round(data.window.duration_seconds / 60)} minutter.
            </p>
            <p>
              Tidssone {data.timezone}
              {data.timezone_assumption ? " (konfigurert antakelse, ikke hentet fra registreringen)" : ""}.
            </p>
            {data.sleep ? (
              <dl className="mt-2 grid gap-1 sm:grid-cols-2">
                <div>Søvntid: {formatMaybe(data.sleep.sleep_seconds == null ? null : Math.round(data.sleep.sleep_seconds / 60), "min")}</div>
                <div>Søvnscore: {formatMaybe(data.sleep.sleep_score)}</div>
                <div>Lagret våkentid: {formatMaybe(data.sleep.awake_seconds == null ? null : Math.round(data.sleep.awake_seconds / 60), "min")}</div>
                <div>Garmins antall oppvåkninger: {formatMaybe(data.sleep.garmin_wake_episodes)}</div>
                <div>Avledede våkenperioder: {formatMaybe(data.sleep.derived_awake_period_count)}</div>
              </dl>
            ) : null}
            {data.sleep ? <p className="mt-2 text-xs text-slate-500">{data.sleep.derived_awake_basis}</p> : null}
            <p className="mt-2 text-xs text-slate-500">Søvnstadier og våkenperioder er klokkeestimater.</p>
          </section>

          {cursor != null ? (
            <section className="rounded-lg border border-slate-200 p-3 text-sm" aria-live="polite">
              <h3 className="font-medium">Markør {formatLocalClock(cursor, timeZone)}</h3>
              <ul className="mt-1 space-y-1">
                {data.tracks.map((track) => {
                  const gap = track.gap_ms || 15 * 60 * 1000;
                  const sample = nearestSample(track.points, cursor, gap / 2);
                  if (!track.points.length) return null;
                  return (
                    <li key={track.id}>
                      {TRACK_LABEL[track.id] || track.id}:{" "}
                      {sample
                        ? `${sample.v} ${UNIT_LABEL[track.unit] || track.unit} kl. ${formatLocalClock(sample.t, timeZone)}`
                        : "Ingen måling nær markøren"}
                    </li>
                  );
                })}
              </ul>
            </section>
          ) : null}

          {data.tracks.map((track) => (
            <div
              key={track.id}
              className={PRIMARY_TRACKS.has(track.id) || showMore ? "" : "hidden md:block"}
            >
              <TrackPanel
                track={track}
                timeZone={timeZone}
                start={visibleStart}
                end={visibleEnd}
                cursor={cursor}
                onCursor={setCursor}
                onZoom={(start, end) => setZoom({ start, end })}
              />
            </div>
          ))}

          <section className="rounded-lg border border-slate-200 p-3 text-sm">
            <h3 className="font-medium">Datagrunnlag</h3>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              {data.limitations.map((item) => <li key={item}>{item}</li>)}
            </ul>
            <Link className="mt-3 inline-block underline" href={data.repair.href}>
              Etterfyll manglende data for {data.repair.start_date}–{data.repair.end_date}
            </Link>
          </section>
        </>
      ) : null}
    </div>
  );
}

function TrackPanel({
  track,
  timeZone,
  start,
  end,
  cursor,
  onCursor,
  onZoom,
}: {
  track: TimelineTrack;
  timeZone: string;
  start: number;
  end: number;
  cursor: number | null;
  onCursor: (value: number | null) => void;
  onZoom: (start: number, end: number) => void;
}) {
  const gap = track.gap_ms || 15 * 60 * 1000;
  const points = track.points.filter((point) => point.t >= start && point.t <= end);
  const sample = cursor == null ? null : nearestSample(points, cursor, gap / 2);
  const chartData = useMemo(() => seriesWithGaps(points, gap), [points, gap]);
  const unit = UNIT_LABEL[track.unit] || track.unit;
  const daily = Array.isArray(track.summary?.daily) ? track.summary?.daily as Array<Record<string, unknown>> : [];

  const moveCursor = (next: number) => {
    onCursor(Math.min(end, Math.max(start, next)));
  };

  return (
    <section className="rounded-lg border border-slate-200 p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-medium text-slate-900">{TRACK_LABEL[track.id] || track.id}</h3>
        <p className="text-xs text-slate-500">{STATUS_LABEL[track.status] || track.status} · {unit}</p>
      </div>
      {track.aggregated ? <p className="text-xs text-amber-800">Kurven er nedskalert. Oppsummeringen bruker alle målinger.</p> : null}
      {track.limitations.map((item) => <p key={item} className="text-xs text-slate-500">{item}</p>)}

      {track.kind === "interval" || track.id === "sleep_stages" || track.id === "steps" || track.id === "activities" ? (
        <IntervalTrack track={track} timeZone={timeZone} start={start} end={end} />
      ) : null}

      {track.id === "body_battery" ? (
        <div className="mt-2 text-sm">
          {daily.length ? daily.map((row) => (
            <p key={String(row.date)}>
              {String(row.date)}: lagret opplading {formatMaybe(row.charged as number | null)}, lagret tapping {formatMaybe(row.drained as number | null)}.
              Dette er Garmins dagsverdier, ikke en målt intradagskurve.
            </p>
          )) : <p>Ingen lagrede dagsverdier for Body Battery i tidsrommet.</p>}
        </div>
      ) : null}

      {points.length ? (
        <div
          className="mt-2 h-40"
          tabIndex={0}
          role="application"
          aria-label={`${TRACK_LABEL[track.id] || track.id} tidsgraf`}
          onMouseLeave={() => onCursor(null)}
          onKeyDown={(event) => {
            const step = Math.max(60_000, Math.round((end - start) / 48));
            if (event.key === "ArrowRight") {
              event.preventDefault();
              moveCursor((cursor ?? start) + step);
            }
            if (event.key === "ArrowLeft") {
              event.preventDefault();
              moveCursor((cursor ?? start) - step);
            }
            if (event.key === "Home") {
              event.preventDefault();
              onCursor(start);
            }
            if (event.key === "End") {
              event.preventDefault();
              onCursor(end);
            }
          }}
        >
          <ResponsiveContainer width="100%" height="100%">
            <LineChart
              data={chartData}
              onMouseMove={(state) => {
                const label = Number(state?.activeLabel);
                if (Number.isFinite(label)) onCursor(label);
              }}
              onClick={(state) => {
                const label = Number(state?.activeLabel);
                if (Number.isFinite(label)) {
                  const span = Math.max(60_000, (end - start) / 4);
                  onZoom(Math.max(start, label - span), Math.min(end, label + span));
                }
              }}
            >
              <XAxis dataKey="t" type="number" domain={[start, end]} tickFormatter={(value) => formatLocalClock(Number(value), timeZone)} />
              <YAxis width={42} />
              <Tooltip
                content={() => (
                  <div className="rounded border bg-white px-2 py-1 text-xs">
                    {sample
                      ? `${formatLocalClock(sample.t, timeZone)} · ${sample.v} ${unit}${sample.t !== cursor ? ` (målt ${Math.round(Math.abs(sample.t - (cursor || sample.t)) / 1000)} s fra markøren)` : ""}`
                      : "Ingen måling nær markøren"}
                  </div>
                )}
              />
              <Line dataKey="v" dot={false} stroke="#0f766e" isAnimationActive={false} connectNulls={false} />
              {cursor != null ? (
                <ReferenceLine
                  x={cursor}
                  stroke="#334155"
                  label={
                    <ChartHoverLabel
                      plotLeft={42}
                      lines={[
                        { text: formatLocalClock(cursor, timeZone), color: "#0f172a" },
                        {
                          text: sample ? `${sample.v} ${unit}` : "Ingen måling nær markøren",
                          color: "#0f766e",
                        },
                      ]}
                    />
                  }
                />
              ) : null}
            </LineChart>
          </ResponsiveContainer>
        </div>
      ) : null}

      {points.length ? (
        <label className="mt-2 block text-xs text-slate-600">
          Tidspunkt
          <input
            className="mt-1 w-full"
            type="range"
            min={start}
            max={end}
            step={60_000}
            value={cursor ?? start}
            onChange={(event) => onCursor(Number(event.target.value))}
          />
        </label>
      ) : null}

      {track.status_points?.length ? (
        <p className="text-xs text-slate-600">
          {track.status_points.length} tidspunkt har kildekode som ikke er en måleverdi, for eksempel {track.status_points[0].code}.
        </p>
      ) : null}

      {track.summary && track.kind !== "interval" && track.id !== "body_battery" ? (
        <p className="mt-2 text-xs text-slate-600">
          Oppsummering: {String(track.summary.count ?? track.valid_count)} målinger
          {track.summary.min != null ? `, laveste ${String(track.summary.min)}` : ""}
          {track.summary.max != null ? `, høyeste ${String(track.summary.max)}` : ""}.
        </p>
      ) : null}

      <table className="mt-2 w-full text-left text-xs">
        <caption className="sr-only">{TRACK_LABEL[track.id]} oppsummering</caption>
        <tbody>
          <tr><th className="pr-2 font-medium">Kilde</th><td>{track.source}</td></tr>
          <tr><th className="pr-2 font-medium">Gyldige målinger</th><td>{track.valid_count}</td></tr>
          <tr><th className="pr-2 font-medium">Status</th><td>{STATUS_LABEL[track.status] || track.status}</td></tr>
        </tbody>
      </table>
    </section>
  );
}

function IntervalTrack({ track, timeZone, start, end }: { track: TimelineTrack; timeZone: string; start: number; end: number }) {
  const span = Math.max(1, end - start);
  const visible = track.intervals.filter((item) => item.end >= start && item.start <= end);
  return (
    <div className="mt-2 space-y-1">
      {track.id === "sleep_stages" ? (
        <ul className="flex flex-wrap gap-3 text-xs text-slate-600">
          {Object.entries(STAGE_LABEL).map(([stage, label]) => (
            <li key={stage} className="flex items-center gap-1">
              <span className="inline-block h-3 w-3 rounded" style={{ background: STAGE_COLOR[stage] }} />
              {label}
            </li>
          ))}
        </ul>
      ) : null}
      <div className="relative h-10 rounded bg-slate-100" role="img" aria-label={TRACK_LABEL[track.id]}>
        {visible.map((item) => {
          const left = ((Math.max(item.start, start) - start) / span) * 100;
          const width = ((Math.min(item.end, end) - Math.max(item.start, start)) / span) * 100;
          const stage = item.stage ? (STAGE_LABEL[item.stage] || item.stage) : null;
          const label = stage || (item.steps != null ? `${item.steps} skritt` : item.name || "Aktivitet");
          const showLabel = !item.stage && width >= 8;
          const body = (
            <span
              title={`${formatLocalClock(item.start, timeZone)}–${formatLocalClock(item.end, timeZone)} ${label}`}
              className="absolute top-1 h-8 overflow-hidden rounded text-[10px] text-white"
              style={{ left: `${left}%`, width: `${Math.max(width, 0.4)}%`, background: STAGE_COLOR[item.stage || ""] || "#0f766e" }}
            >
              {showLabel ? label : ""}
            </span>
          );
          return item.href ? <Link key={`${item.start}-${item.activity_id}`} href={item.href}>{body}</Link> : <span key={`${item.start}-${label}`}>{body}</span>;
        })}
      </div>
      {track.id === "sleep_stages" ? (
        <ul className="text-xs text-slate-600">
          {visible.filter((item) => item.stage === "AWAKE").map((item) => (
            <li key={`awake-${item.start}`}>
              Våken {formatLocalClock(item.start, timeZone)}–{formatLocalClock(item.end, timeZone)}
            </li>
          ))}
        </ul>
      ) : null}
      {track.id === "steps" && track.summary ? <p className="text-xs">Skritt i viste intervaller: {String(track.summary.steps ?? "Mangler")}</p> : null}
    </div>
  );
}
