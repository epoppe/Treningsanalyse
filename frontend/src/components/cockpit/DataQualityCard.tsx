import Link from "next/link";
import type { DataQualityOverview, QualitySource } from "@/types/today";

const WINDOWS = [7, 28, 90] as const;
const ORIGIN = { measured: "Målt", imported: "Importert", estimated: "Estimert", calculated: "Beregnet" };
const STATUS: Record<string, string> = {
  failed: "Lesing feilet", missing: "Mangler", stale: "Foreldet", aging: "Eldre", incomplete: "Ufullstendig",
  not_applicable: "Ingen aktuelle økter",
};

const calendar = new Intl.DateTimeFormat("nb-NO", { day: "numeric", month: "short", timeZone: "UTC" });
const clock = new Intl.DateTimeFormat("nb-NO", {
  day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
  timeZone: "Europe/Oslo",
});

function dateLabel(iso: string) {
  return calendar.format(new Date(iso));
}

function SourceLabel({ row }: { row: QualitySource }) {
  const label = STATUS[row.status];
  return (
    <div>
      <span className="font-medium text-slate-900">{row.label}</span>
      <div className="text-xs font-normal text-slate-600">
        {ORIGIN[row.origin]}
        {label ? <span className="text-amber-800"> · {label}</span> : null}
        {row.age_days != null ? ` · ${row.age_days} ${row.age_days === 1 ? "dag" : "dager"}` : ""}
      </div>
    </div>
  );
}

function syncLabel(sync: DataQualityOverview["latest_sync"]) {
  if (sync?.status === "failed") {
    return sync.sync_status === "PARTIAL_SUCCESS" ? "Delvis importert" : "Import mislyktes";
  }
  if (sync?.status === "processing") return "Import pågår";
  if (sync?.status === "queued") return "Import i kø";
  if (sync?.status === "completed") {
    return sync.sync_status === "PARTIAL_SUCCESS" ? "Grunnimport fullført med mangler" : "Import fullført";
  }
  return "Ingen kjent importstatus";
}

export function DataQualityCard({ overview, forceOpen = false }: { overview: DataQualityOverview; forceOpen?: boolean }) {
  const { activity, sources, calculations, retry, derived, latest_sync: sync, window_days: days } = overview;
  const gaps = activity.unverified_dates.length;
  const incomplete = derived.status === "incomplete" || derived.status === "degraded";
  const stale = (calculations || []).some((row) => row.status === "stale");
  const needsAttention = sync?.status === "failed" || sync?.sync_status === "PARTIAL_SUCCESS" ||
    incomplete || stale || gaps > 0;

  return (
    <details className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700 shadow-sm" open={forceOpen}>
      <summary className="cursor-pointer rounded-sm focus-visible:outline-slate-900">
        <span className="font-semibold text-slate-900">Datakvalitet</span>
        <span className={needsAttention ? "text-amber-800" : "text-slate-600"}>
          {" · "}{syncLabel(sync)}
          {incomplete ? " · Ufullstendige beregninger" : ""}
          {stale ? " · Foreldede prestasjonstall" : ""}
          {gaps ? ` · ${gaps} ${gaps === 1 ? "ubekreftet dag" : "ubekreftede dager"}` : ""}
        </span>
      </summary>
      <div className="mt-3 space-y-3 border-t border-slate-100 pt-3">
        <div>
          <p className="font-medium text-slate-900">
            Siste aktivitetssynk{sync?.at ? ` · ${clock.format(new Date(sync.at))} (Oslo)` : ""}
          </p>
          {sync?.message ? <p>{sync.message}</p> : null}
          {incomplete ? (
            <p className="text-amber-800">
              Økter med manglende beregninger som berører dagens råd: {derived.skipped_count}
              {derived.timed_out_count ? ` (herav ${derived.timed_out_count} med tidsavbrudd)` : ""}.
              {derived.snapshot_incomplete ? " Samlede prestasjonstall ble ikke oppdatert." : ""}
            </p>
          ) : null}
          {retry.pending || retry.quarantined || retry.missing_data ? (
            <p className="mt-1 text-xs">
              Alle perioder: {retry.pending} venter på nytt forsøk ved synk
              {retry.next_retry_at ? ` (tidligst ${clock.format(new Date(retry.next_retry_at))}, Oslo)` : ""}.
              {retry.quarantined ? ` ${retry.quarantined} krever manuelt nytt forsøk.` : ""}
              {retry.missing_data ? ` ${retry.missing_data} venter på grunndata.` : ""}
            </p>
          ) : null}
          {retry.snapshot_status === "pending" ? (
            <p className="text-xs">
              Ny beregning av prestasjonstall venter
              {retry.snapshot_next_retry_at ? ` (tidligst ${clock.format(new Date(retry.snapshot_next_retry_at))}, Oslo)` : ""}.
            </p>
          ) : null}
          {retry.snapshot_status === "failed" ? (
            <p className="text-xs text-amber-800">Beregning av prestasjonstall feilet. Prøv igjen manuelt.</p>
          ) : null}
          {retry.snapshot_status === "missing_data" ? (
            <p className="text-xs">Beregning av prestasjonstall venter på grunndata.</p>
          ) : null}
        </div>
        <div>
          <p className="font-medium text-slate-900">
            Datadekning · {dateLabel(overview.start)}–{dateLabel(overview.end)} ({days} dager)
          </p>
          <p>
            Dager med økt: {activity.active_days} · Bekreftet uten økt: {activity.confirmed_empty_days}
            {activity.latest ? ` · Siste økt: ${dateLabel(activity.latest)}` : ""}
          </p>
          {gaps ? (
            <details className="text-amber-800">
              <summary className="cursor-pointer">Ubekreftede dager er ikke nødvendigvis hviledager.</summary>
              <p className="mt-1 text-xs">{activity.unverified_dates.map(dateLabel).join(", ")}</p>
            </details>
          ) : null}
          {activity.count ? (
            <p className="mt-1 text-xs">
              Av {activity.count} {activity.count === 1 ? "økt" : "økter"} har {activity.with_hr} pulsdata og{" "}
              {activity.with_load} belastning (TSS eller EPOC).
            </p>
          ) : null}
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs tabular-nums">
            <caption className="mb-2 text-left text-slate-600">
              Dekning i dager frem til {dateLabel(overview.end)}. FIT teller relevante uteøkter og
              Training Effect teller økter med både aerob og anaerob verdi. Alder gjelder siste tilgjengelige dag.
            </caption>
            <thead>
              <tr>
                <th scope="col">Kilde</th>
                {WINDOWS.map((n) => <th scope="col" key={n} className="px-2">{n} d</th>)}
                <th scope="col">Siste vellykkede synk (Oslo)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {sources.map((row) => (
                <tr key={row.key}>
                  <th scope="row" className="py-2"><SourceLabel row={row} /></th>
                  {WINDOWS.map((n) => {
                    const { present, expected } = row.coverage[n];
                    return (
                      <td key={n} className="whitespace-nowrap px-2">
                        {expected === 0 ? "–" : present == null ? "Ukjent" : `${present}/${expected}`}
                      </td>
                    );
                  })}
                  <td>{row.last_success_at ? clock.format(new Date(row.last_success_at)) : "Ukjent"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <details>
          <summary className="cursor-pointer font-medium text-slate-900">Siste vellykkede beregning (Oslo)</summary>
          <dl className="mt-2 divide-y divide-slate-100 text-xs">
            {calculations.map((row) => (
              <div key={row.key} className="flex items-center justify-between gap-2 py-2">
                <dt><SourceLabel row={row} /></dt>
                <dd>{row.last_success_at ? clock.format(new Date(row.last_success_at)) : "Ukjent"}</dd>
              </div>
            ))}
          </dl>
        </details>
        <Link className="inline-block font-medium text-slate-900 underline" href="/synkronisering">
          Gå til synkronisering
        </Link>
      </div>
    </details>
  );
}
