import Link from "next/link";
import type { DataQualityOverview } from "@/types/today";

const calendar = new Intl.DateTimeFormat("nb-NO", { day: "numeric", month: "short", timeZone: "UTC" });
const clock = new Intl.DateTimeFormat("nb-NO", {
  day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
  timeZone: "Europe/Oslo",
});

function dateLabel(iso: string) {
  return calendar.format(new Date(iso));
}

function syncLabel(sync: DataQualityOverview["latest_sync"]) {
  if (sync?.status === "failed") {
    return sync.sync_status === "PARTIAL_SUCCESS" ? "Delvis importert" : "Import mislyktes";
  }
  if (sync?.status === "processing") return "Import pågår";
  if (sync?.status === "queued") return "Import i kø";
  if (sync?.status === "completed") return "Import fullført";
  return "Ingen kjent importstatus";
}

export function DataQualityCard({ overview }: { overview: DataQualityOverview }) {
  const { activity, health, derived, latest_sync: sync, window_days: days } = overview;
  const gaps = activity.unverified_dates.length;
  const incomplete = derived.status === "incomplete" || derived.status === "degraded";
  const needsAttention = sync?.status === "failed" || incomplete || gaps > 0;

  return (
    <details className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700 shadow-sm">
      <summary className="cursor-pointer rounded-sm focus-visible:outline-slate-900">
        <span className="font-semibold text-slate-900">Datakvalitet</span>
        <span className={needsAttention ? "text-amber-800" : "text-slate-600"}>
          {" · "}{syncLabel(sync)}
          {incomplete ? " · Ufullstendige beregninger" : ""}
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
              Økter med manglende beregninger: {derived.skipped_count}
              {derived.timed_out_count ? ` (herav ${derived.timed_out_count} med tidsavbrudd)` : ""}.
              {derived.snapshot_incomplete ? " Samlede prestasjonstall ble ikke oppdatert." : ""}
            </p>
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
              Av {activity.count} {activity.count === 1 ? "økt" : "økter"} har {activity.with_hr} pulsdata,{" "}
              {activity.with_load} belastning (TSS eller EPOC) og {activity.with_details} detaljdata.
            </p>
          ) : null}
        </div>
        <dl className="grid gap-2 sm:grid-cols-3">
          {health.map((row) => (
            <div key={row.key} className="rounded-lg bg-slate-50 px-3 py-2">
              <dt className="font-medium text-slate-900">{row.label}</dt>
              <dd className="text-xs">
                {row.latest ? `${row.days} av ${days} dager · Sist ${dateLabel(row.latest)}` : "Mangler i perioden"}
              </dd>
            </div>
          ))}
        </dl>
        <Link className="inline-block font-medium text-slate-900 underline" href="/synkronisering">
          Gå til synkronisering
        </Link>
      </div>
    </details>
  );
}
