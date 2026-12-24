"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import {
  useRecordAge,
  useRecordCategory,
  useRecordDistances,
  useRecordHistory,
  useRecordIndexStatus,
  useRecordMatrix,
  useRecordMilestones,
  useRecordOverride,
  useRecordRanking,
  useRecordReview,
  useRebuildRecords,
  useRecordsOverview,
} from "@/hooks/useRecords";
import { RecordQualityBadge } from "./RecordQualityBadge";

const TABS = [
  ["overview", "Oversikt"],
  ["distances", "Distanser"],
  ["durations", "Tidsperioder"],
  ["heart", "Puls"],
  ["durability", "Utholdenhet"],
  ["segments", "Ruter og segmenter"],
  ["hills", "Motbakker"],
  ["age", "Alder"],
  ["milestones", "Milepæler"],
  ["history", "Historikk"],
  ["review", "Til kontroll"],
] as const;

const PERIODS = [
  ["ALL_TIME", "Personlig rekord"],
  ["CALENDAR_YEAR", "Årsbeste"],
  ["PREVIOUS_CALENDAR_YEAR", "Forrige år"],
  ["LAST_30_DAYS", "Siste 30 dager"],
  ["LAST_90_DAYS", "Siste 90 dager"],
  ["LAST_180_DAYS", "Siste 180 dager"],
  ["LAST_365_DAYS", "Siste 365 dager"],
  ["LAST_2_YEARS", "Siste 2 år"],
  ["LAST_5_YEARS", "Siste 5 år"],
  ["CUSTOM_PERIOD", "Egendefinert"],
];

const RANKING_MODES = [
  ["BEST_PER_ACTIVITY", "Beste per aktivitet"],
  ["BEST_PER_DAY", "Beste per dag"],
  ["DISTINCT_EFFORTS", "Ulike gjennomføringer"],
];

function formatTime(seconds?: number | null) {
  if (seconds == null) return "–";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function paceLabel(elapsed?: number | null, distance?: number | null) {
  if (!elapsed || !distance) return "–";
  return `${formatTime(elapsed / (distance / 1000))} /km`;
}

export function RecordsArchive() {
  const [tab, setTab] = useState<(typeof TABS)[number][0]>("overview");
  const [period, setPeriod] = useState("ALL_TIME");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [quality, setQuality] = useState("");
  const [rankingMode, setRankingMode] = useState("BEST_PER_ACTIVITY");
  const [selected, setSelected] = useState<string | null>("dist_5000");
  const [matrixBy, setMatrixBy] = useState("year");
  const [matrixView, setMatrixView] = useState("absolute");
  const overview = useRecordsOverview();
  const distances = useRecordDistances(period, dateFrom, dateTo, quality);
  const durations = useRecordCategory("/records/durations", period);
  const heart = useRecordCategory("/records/heart-rate", period);
  const durability = useRecordCategory("/records/durability", period);
  const segments = useRecordCategory("/records/segments", period);
  const age = useRecordAge();
  const milestones = useRecordMilestones();
  const review = useRecordReview();
  const history = useRecordHistory(selected);
  const ranking = useRecordRanking(selected, rankingMode);
  const matrix = useRecordMatrix(matrixBy);
  const index = useRecordIndexStatus();
  const rebuild = useRebuildRecords();
  const override = useRecordOverride();

  const favoriteRows = useMemo(() => {
    const favorites = new Set((overview.data?.favorite_distances_m || []).map((value: number) => Number(value)));
    return (distances.data?.rows || []).filter((row: any) => favorites.has(Number(row.distance_m)) || tab === "distances");
  }, [distances.data, overview.data, tab]);

  const selectedRow = (distances.data?.rows || []).find((row: any) => row.record_definition_id === selected);
  const selectedRecord = selectedRow?.personal_record;

  return (
    <div className="mx-auto max-w-6xl space-y-4 px-3 py-4">
      <header className="space-y-1">
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Analyse</p>
        <h1 className="text-2xl font-semibold text-slate-900">Mine rekorder</h1>
        <p className="text-sm text-slate-600">Observerte prestasjoner med sporbar aktivitet og tidsintervall. Modelljusterte verdier holdes separat.</p>
      </header>

      <div className="flex flex-wrap gap-2 text-sm">
        {PERIODS.map(([id, label]) => (
          <button key={id} type="button" className={`rounded px-2 py-1 ${period === id ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setPeriod(id)}>
            {label}
          </button>
        ))}
        <select className="rounded border px-2 py-1" value={quality} onChange={(event) => setQuality(event.target.value)}>
          <option value="">Alle godkjente</option>
          <option value="AUTO_ACCEPTED">AUTO_ACCEPTED</option>
          <option value="VERIFIED">VERIFIED</option>
        </select>
        <select className="rounded border px-2 py-1" value={rankingMode} onChange={(event) => setRankingMode(event.target.value)}>
          {RANKING_MODES.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
        <button type="button" className="rounded border px-2 py-1" onClick={() => rebuild.mutate()} disabled={rebuild.isPending}>
          Analyser historikk
        </button>
        <span className="text-xs text-slate-500">
          Indeks: {index.data?.status || "ukjent"}
          {index.data?.remaining != null ? ` · gjenstår ${index.data.remaining}` : ""}
        </span>
      </div>
      {period === "CUSTOM_PERIOD" ? (
        <div className="flex flex-wrap gap-2 text-sm">
          <input type="date" className="rounded border px-2 py-1" value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} />
          <input type="date" className="rounded border px-2 py-1" value={dateTo} onChange={(event) => setDateTo(event.target.value)} />
        </div>
      ) : null}

      <div className="flex flex-wrap gap-1">
        {TABS.map(([id, label]) => (
          <button key={id} type="button" className={`rounded px-2 py-1 text-sm ${tab === id ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>

      {tab === "overview" ? (
        <section className="grid gap-2 sm:grid-cols-3">
          <Stat label="Gjeldende distanserekorder" value={overview.data?.current_record_count} metric="record_personal" />
          <Stat label="Nye rekorder i år" value={overview.data?.new_records_this_year} metric="record_year" />
          <Stat label="Nye siste 90 dager" value={overview.data?.new_records_last_90_days} metric="record_365" />
          <Stat label="Til kontroll" value={overview.data?.review_count} metric="record_review" />
          <div className="rounded border p-3 text-sm sm:col-span-2">
            <div className="font-medium">Siste personlige rekord</div>
            <div>{overview.data?.last_record ? `${overview.data.last_record.record_definition_id} · ${overview.data.last_record.date}` : "Ingen rekord indeksert ennå."}</div>
            <p className="mt-2 text-xs text-slate-500">{overview.data?.adjusted_records?.reason} <InfoTooltip metric="record_adjusted" /></p>
            {overview.data?.next_milestone ? (
              <p className="mt-1 text-xs text-slate-500">
                Nærmeste åpne milepæl: {overview.data.next_milestone.distance_m} m {overview.data.next_milestone.comparison === "UNDER" ? "under" : "under eller lik"} {formatTime(overview.data.next_milestone.threshold_seconds)}
              </p>
            ) : null}
          </div>
        </section>
      ) : null}

      {tab === "distances" || tab === "overview" ? (
        <DistanceTable rows={tab === "overview" ? favoriteRows : distances.data?.rows || []} onSelect={setSelected} />
      ) : null}

      {selectedRecord && (tab === "distances" || tab === "overview" || tab === "history") ? (
        <RecordDetail record={selectedRecord} ranking={ranking.data?.rows || []} />
      ) : null}

      {tab === "durations" ? <SimpleTable rows={durations.data?.rows || []} valueKey="distance" /> : null}
      {tab === "heart" ? (
        <div className="space-y-3">
          <p className="text-sm text-slate-600">Pulsbegrensede rekorder bruker tidsvektet snittpuls. <InfoTooltip metric="record_hr_cap" /></p>
          <SimpleTable rows={heart.data?.heart_rate_cap?.rows || []} />
          <SimpleTable rows={heart.data?.lowest_hr?.rows || []} />
        </div>
      ) : null}
      {tab === "durability" ? (
        <div className="space-y-3">
          <p className="text-sm text-slate-600">Utholdenhetsrekorder krever tidligere belastning i samme økt. <InfoTooltip metric="record_durability" /></p>
          <SimpleTable rows={durability.data?.durability?.rows || []} />
          <SimpleTable rows={durability.data?.closing?.rows || []} />
        </div>
      ) : null}
      {tab === "segments" ? (
        <div className="space-y-3">
          <SimpleTable rows={segments.data?.segments?.rows || []} />
          <SimpleTable rows={segments.data?.routes?.rows || []} />
        </div>
      ) : null}
      {tab === "hills" ? <SimpleTable rows={segments.data?.hills?.rows || []} /> : null}
      {tab === "age" ? (
        <section className="space-y-2 text-sm">
          <p>Aldersbestemt rekord <InfoTooltip metric="record_age" /></p>
          {!age.data?.available ? <p>{age.data?.reason || "Fødselsdato mangler."}</p> : (
            <ul className="space-y-1">
              {(age.data.by_age || []).slice(0, 30).map((row: any) => (
                <li key={`${row.distance_m}-${row.age}`}>{row.distance_m} m som {row.age}-åring: {formatTime(row.best?.elapsed_seconds)}</li>
              ))}
            </ul>
          )}
          <p className="text-xs text-slate-500">{age.data?.age_grading?.reason}</p>
          <BirthDateForm />
        </section>
      ) : null}
      {tab === "milestones" ? (
        <ul className="space-y-1 text-sm">
          {(milestones.data?.rows || []).map((row: any) => (
            <li key={row.milestone_id}>
              {row.distance_m} m {row.comparison === "UNDER" ? "under" : "under eller lik"} {formatTime(row.threshold_seconds)}:
              {row.achieved ? ` ${row.date}` : " ikke nådd"}
              {row.uncertain ? " · usikker presisjon" : ""}
            </li>
          ))}
        </ul>
      ) : null}
      {tab === "history" ? (
        <section className="space-y-2">
          <p className="text-sm">Rekordprogresjon <InfoTooltip metric="record_progression" /></p>
          <select className="rounded border px-2 py-1 text-sm" value={selected || ""} onChange={(event) => setSelected(event.target.value)}>
            {(distances.data?.rows || []).map((row: any) => (
              <option key={row.record_definition_id} value={row.record_definition_id}>{row.label}</option>
            ))}
          </select>
          <HistoryChart points={history.data?.points || []} progression={history.data?.progression || []} />
          <ol className="space-y-1 text-sm">
            {(history.data?.progression || []).map((step: any) => (
              <li key={step.candidate_id}>
                {step.date}: {formatTime(step.value)}
                {step.improvement ? ` · forbedring ${step.improvement.toFixed(1)} s` : " · første kvalifiserte resultat"}
              </li>
            ))}
          </ol>
          <div className="flex gap-2 text-sm">
            <button type="button" className={`rounded px-2 py-1 ${matrixBy === "year" ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setMatrixBy("year")}>År</button>
            <button type="button" className={`rounded px-2 py-1 ${matrixBy === "age" ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setMatrixBy("age")}>Alder</button>
            <button type="button" className={`rounded px-2 py-1 ${matrixView === "absolute" ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setMatrixView("absolute")}>Tider</button>
            <button type="button" className={`rounded px-2 py-1 ${matrixView === "pct" ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setMatrixView("pct")}>Prosent av rekord</button>
          </div>
          <MatrixTable data={matrix.data} view={matrixView} />
        </section>
      ) : null}
      {tab === "review" ? (
        <ul className="space-y-2 text-sm">
          {(review.data?.rows || []).map((row: any) => (
            <li key={row.candidate_id} className="rounded border p-2">
              <div>{row.name} · {formatTime(row.elapsed_seconds)} · {row.date}</div>
              <div className="text-xs text-slate-500">{(row.quality_flags || []).join(", ")}</div>
              <div className="mt-1 flex flex-wrap gap-2">
                <button type="button" className="rounded border px-2 py-0.5" onClick={() => override.mutate({ candidateId: row.candidate_id, action: "approve" })}>Godkjenn</button>
                <button type="button" className="rounded border px-2 py-0.5" onClick={() => override.mutate({ candidateId: row.candidate_id, action: "reject" })}>Avvis</button>
                <button type="button" className="rounded border px-2 py-0.5" onClick={() => override.mutate({ candidateId: row.candidate_id, action: "document_test" })}>Dokumentert test</button>
                <button type="button" className="rounded border px-2 py-0.5" onClick={() => override.mutate({ candidateId: row.candidate_id, action: "reset" })}>Tilbakestill</button>
                <Link className="underline" href={`/activities/${row.activity_id}`}>Åpne aktivitet</Link>
              </div>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function Stat({ label, value, metric }: { label: string; value?: number; metric: string }) {
  return (
    <div className="rounded border p-3">
      <div className="text-xs text-slate-500">{label} <InfoTooltip metric={metric} /></div>
      <div className="text-xl font-semibold">{value ?? "–"}</div>
    </div>
  );
}

function DistanceTable({ rows, onSelect }: { rows: any[]; onSelect: (id: string) => void }) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-left text-sm">
        <thead>
          <tr className="border-b text-xs text-slate-500">
            <th className="py-2 pr-3">Distanse</th>
            <th className="py-2 pr-3">Personlig rekord <InfoTooltip metric="record_personal" /></th>
            <th className="py-2 pr-3">Dato</th>
            <th className="py-2 pr-3">Årsbeste <InfoTooltip metric="record_year" /></th>
            <th className="py-2 pr-3">Beste 90 dager</th>
            <th className="py-2 pr-3">Forskjell</th>
            <th className="py-2 pr-3">Tempo</th>
            <th className="py-2 pr-3">Puls</th>
            <th className="py-2 pr-3">Kvalitet</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.record_definition_id} className="border-b">
              <td className="py-2 pr-3">
                <button type="button" className="underline" onClick={() => onSelect(row.record_definition_id)}>{row.label}</button>
              </td>
              <td className="py-2 pr-3">{formatTime(row.personal_record?.elapsed_seconds)}</td>
              <td className="py-2 pr-3">{row.personal_record?.date || "–"}</td>
              <td className="py-2 pr-3">{formatTime(row.year_best?.elapsed_seconds)}</td>
              <td className="py-2 pr-3">{formatTime(row.best_90_days?.elapsed_seconds)}</td>
              <td className="py-2 pr-3">{row.gap_to_record_seconds == null ? "–" : `${row.gap_to_record_seconds.toFixed(1)} s`}</td>
              <td className="py-2 pr-3">{paceLabel(row.personal_record?.elapsed_seconds, row.distance_m)}</td>
              <td className="py-2 pr-3">{row.personal_record?.average_hr == null ? "–" : Math.round(row.personal_record.average_hr)}</td>
              <td className="py-2 pr-3"><RecordQualityBadge status={row.personal_record?.quality_status} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RecordDetail({ record, ranking }: { record: any; ranking: any[] }) {
  return (
    <section className="space-y-2 rounded border p-3 text-sm">
      <h2 className="font-medium">{record.name}</h2>
      <p>
        {formatTime(record.elapsed_seconds)} · {record.date} · intervall {Math.round(record.start_distance_m || 0)}–{Math.round(record.end_distance_m || 0)} m
      </p>
      <p className="text-xs text-slate-500">
        Kilde {record.source_type} · tidsgrunnlag {record.time_basis} · algoritme {record.algorithm_version}
      </p>
      <div className="flex flex-wrap gap-3">
        <Link className="underline" href={`/activities/${record.activity_id}`}>Åpne aktivitet</Link>
        <Link className="underline" href="/aktiviteter">Sammenlign</Link>
        <Link className="underline" href={`/avspilling/${record.activity_id}?start=${record.start_distance_m || 0}&end=${record.end_distance_m || 0}`}>Spill av</Link>
      </div>
      <ol className="space-y-1">
        {ranking.slice(0, 10).map((row) => (
          <li key={row.candidate_id}>#{row.rank} {formatTime(row.elapsed_seconds)} · {row.date}</li>
        ))}
      </ol>
    </section>
  );
}

function SimpleTable({ rows, valueKey }: { rows: any[]; valueKey?: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-left text-sm">
        <thead>
          <tr className="border-b text-xs text-slate-500">
            <th className="py-2 pr-3">Kategori</th>
            <th className="py-2 pr-3">Beste</th>
            <th className="py-2 pr-3">Dato</th>
            <th className="py-2 pr-3">Antall</th>
          </tr>
        </thead>
        <tbody>
          {rows.filter((row) => row.best).map((row) => (
            <tr key={row.record_definition_id} className="border-b">
              <td className="py-2 pr-3">{row.name}</td>
              <td className="py-2 pr-3">{valueKey === "distance" ? `${Math.round(row.best.distance_m)} m` : formatTime(row.best.elapsed_seconds)}</td>
              <td className="py-2 pr-3">{row.best.date}</td>
              <td className="py-2 pr-3">{row.count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function HistoryChart({ points, progression }: { points: any[]; progression: any[] }) {
  if (!points.length) return <p className="text-sm text-slate-600">Ingen kvalifiserte prestasjoner.</p>;
  const values = points.map((point) => point.metric_value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(1, max - min);
  const dates = points.map((point) => Date.parse(point.date));
  const minDate = Math.min(...dates);
  const maxDate = Math.max(...dates);
  const dateSpan = Math.max(1, maxDate - minDate);
  const xOf = (iso: string) => 20 + ((Date.parse(iso) - minDate) / dateSpan) * 600;
  // Reversert akse: raskere tider øverst.
  const yOf = (value: number) => 20 + ((max - value) / span) * 140;
  return (
    <svg viewBox="0 0 640 180" className="h-44 w-full rounded border bg-white">
      {points.map((point) => (
        <circle key={point.candidate_id} cx={xOf(point.date)} cy={yOf(point.metric_value)} r="3" fill="#0f172a">
          <title>{`${point.date} · ${formatTime(point.elapsed_seconds)} · ${point.quality_status}`}</title>
        </circle>
      ))}
      {progression.map((step) => (
        <circle key={step.candidate_id} cx={xOf(step.date)} cy={yOf(step.value)} r="5" fill="#0369a1">
          <title>{`${step.date} · ${formatTime(step.value)}`}</title>
        </circle>
      ))}
    </svg>
  );
}

function MatrixTable({ data, view }: { data: any; view: string }) {
  if (!data?.available) return <p className="text-sm">{data?.reason || "Matrise utilgjengelig."}</p>;
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-left text-xs">
        <thead>
          <tr>
            <th className="py-1 pr-2">Distanse</th>
            {(data.columns || []).map((column: any) => <th key={column} className="py-1 pr-2">{column}</th>)}
          </tr>
        </thead>
        <tbody>
          {(data.rows || []).map((row: any) => (
            <tr key={row.distance_m}>
              <td className="py-1 pr-2">{row.label}</td>
              {row.cells.map((cell: any) => {
                const pct = cell.pct_of_record;
                const shade = cell.value == null ? "#f1f5f9" : `rgba(3,105,161,${Math.max(0.12, Math.min(0.7, 2 - (pct || 100) / 50))})`;
                return (
                  <td key={cell.column} className="py-1 pr-2" style={{ background: shade }} title={`${cell.count} kvalifiserte`}>
                    {cell.value == null ? "–" : view === "pct" ? `${pct?.toFixed(1)} %` : formatTime(cell.value)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function BirthDateForm() {
  const [value, setValue] = useState("");
  return (
    <form
      className="flex gap-2"
      onSubmit={async (event) => {
        event.preventDefault();
        await fetch("/api/records/profile", {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ birth_date: value }),
        });
      }}
    >
      <input type="date" className="rounded border px-2 py-1" value={value} onChange={(event) => setValue(event.target.value)} />
      <button type="submit" className="rounded border px-2 py-1">Lagre fødselsdato</button>
    </form>
  );
}
