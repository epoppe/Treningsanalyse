"use client";

import { useState } from "react";
import IntensityDistributionResponseView from "@/components/analysis/IntensityDistributionResponse";
import { formatNbNumber, formatSignedPercent } from "@/components/analysis/trainingResponseScatterUtils";
import type {
  SpeedResponseAssociation,
  ThresholdTimeCoverageDiagnostics,
  ThresholdTimeDoseGroupId,
  ThresholdTimeDoseResponseGroup,
  ThresholdTimeDoseResponsePayload,
  ThresholdTimeMonthlyCoverage,
  ThresholdTimeResponsePayload,
} from "@/types/analysis";

const GROUP_LABELS: Record<ThresholdTimeDoseGroupId, string> = {
  UNDER_15: "0 til under 15 minutter",
  FROM_15_TO_30: "15 til under 30 minutter",
  FROM_30_TO_45: "30 til under 45 minutter",
  FROM_45_TO_60: "45 til under 60 minutter",
  FROM_60: "60 minutter eller mer",
};

const METHOD_TEXT = [
  "Vi summerer registrert tid med puls mellom 92 og 100 prosent av din historiske terskelpuls i alle relevante løpeturer.",
  "Dette inkluderer også tid fra konkurranser, tempoøkter, intervaller og andre løpeturer.",
  "Puls reagerer med forsinkelse. Registrert tid nær terskelpuls kan derfor avvike fra faktisk arbeidstid ved terskelintensitet.",
  "Perioder med utilstrekkelig pulsdekning utelates fra sammenhengsanalysen.",
];

interface ThresholdTimeDoseResponseProps {
  payload?: ThresholdTimeResponsePayload | null;
}

function groupLabel(groupId: string) {
  return GROUP_LABELS[groupId as ThresholdTimeDoseGroupId] || groupId;
}

function formatCoverage(value: number | null | undefined) {
  if (value == null) return "ikke beregnet";
  return `${formatNbNumber(value, 1)} %`;
}

function formatCountShare(count: number, total: number, pct: number | null | undefined) {
  if (total <= 0 || pct == null) return `${count} av ${total} · ikke beregnet`;
  return `${count} av ${total} · ${formatCoverage(pct)}`;
}

function monthShare(count: number, total: number, pct: number | null | undefined) {
  if (total <= 0 || pct == null) return "ikke beregnet";
  return `${count} · ${formatCoverage(pct)}`;
}

function CoverageDiagnostics({ diagnostics }: { diagnostics?: ThresholdTimeCoverageDiagnostics }) {
  const [open, setOpen] = useState(false);
  const [monthsOpen, setMonthsOpen] = useState(false);
  const blocks = diagnostics?.block_diagnostics;
  const months = diagnostics?.monthly_coverage || [];

  return (
    <div className="mt-3 scroll-mt-16 border-t border-slate-200 pt-2" data-testid="threshold-time-coverage">
      <button
        type="button"
        className="text-xs font-medium text-slate-700 underline"
        aria-expanded={open}
        onClick={() => setOpen((current) => !current)}
      >
        {open ? "Skjul datadekning og manglende målinger" : "Datadekning og manglende målinger"}
      </button>
      {open ? (
        <div className="mt-2 space-y-2 text-xs text-slate-700">
          {!diagnostics ? (
            <p>Datadekningen er ikke tilgjengelig i denne analyseresponsen.</p>
          ) : (
            <>
              <dl className="space-y-2 sm:space-y-1">
                {[
                  [
                    "FIT-data",
                    formatCountShare(
                      diagnostics.fit_available_count,
                      diagnostics.total_running_activity_count,
                      diagnostics.fit_coverage_pct,
                    ),
                  ],
                  [
                    "Historisk terskelpuls",
                    formatCountShare(
                      diagnostics.valid_historical_lt2_count,
                      diagnostics.total_running_activity_count,
                      diagnostics.historical_lt2_coverage_pct,
                    ),
                  ],
                  [
                    "Brukbare målinger",
                    formatCountShare(
                      diagnostics.usable_measurement_count,
                      diagnostics.total_running_activity_count,
                      diagnostics.usable_measurement_coverage_pct,
                    ),
                  ],
                  [
                    "Gyldige perioder",
                    blocks
                      ? `${blocks.threshold_time_valid_block_count} av ${blocks.possible_block_count}`
                      : "ikke beregnet",
                  ],
                ].map(([label, value]) => (
                  <div key={label} className="flex flex-col gap-0.5 sm:flex-row sm:items-baseline sm:justify-between sm:gap-3">
                    <dt>{label}</dt>
                    <dd className="tabular-nums sm:text-right">{value}</dd>
                  </div>
                ))}
              </dl>
              <p>
                Tallene gjelder løpeturer i belastningsperiodene. Kildedata og brukbare målinger etter kvalitetskontroll vises hver for seg.
              </p>
              {diagnostics.technical_error_count > 0 ? (
                <p>Noen aktivitetstidsserier kunne ikke leses. Dette kan skyldes en teknisk feil i lokal datalagring.</p>
              ) : null}
              {diagnostics.missing_historical_lt2_count > 0 ? (
                <p>Vi mangler en historisk terskelpuls for enkelte av løpeturene dine.</p>
              ) : null}
              {diagnostics.fit_unavailable_count > 0 ? (
                <p>Det finnes ingen tilgjengelig lokal FIT-tidsserie for enkelte aktiviteter.</p>
              ) : null}
              {diagnostics.limitations.map((text) => (
                <p key={text}>{text}</p>
              ))}
              {blocks ? (
                <p>
                  Av {blocks.possible_block_count} mulige perioder var {blocks.base_valid_block_count} gyldige i den underliggende analysen.
                  {" "}
                  {blocks.threshold_time_valid_block_count} perioder hadde tilstrekkelig terskeltidsgrunnlag.
                </p>
              ) : null}
              <button
                type="button"
                className="text-xs font-medium text-slate-700 underline"
                aria-expanded={monthsOpen}
                onClick={() => setMonthsOpen((current) => !current)}
              >
                {monthsOpen ? "Skjul månedlig dekning" : "Vis månedlig dekning"}
              </button>
              {monthsOpen ? (
                months.length === 0 ? (
                  <p>Ingen analyserte løpeturer i belastningsperiodene.</p>
                ) : (
                  <div>
                    <ul className="space-y-2 sm:hidden">
                      {months.map((row: ThresholdTimeMonthlyCoverage) => (
                        <li key={row.month} className="rounded border border-slate-200 bg-white px-2 py-2">
                          <p className="font-medium text-slate-800">
                            {row.month}
                            {row.partial_month ? " · Delvis måned" : ""}
                          </p>
                          <p>Antall analyserte løpeturer: {row.running_activity_count}</p>
                          <p>FIT-dekning: {monthShare(row.fit_available_count, row.running_activity_count, row.fit_coverage_pct)}</p>
                          <p>
                            LT2-dekning:{" "}
                            {monthShare(
                              row.historical_lt2_available_count,
                              row.running_activity_count,
                              row.historical_lt2_coverage_pct,
                            )}
                          </p>
                          <p>
                            Brukbare målinger:{" "}
                            {monthShare(
                              row.usable_measurement_count,
                              row.running_activity_count,
                              row.usable_measurement_coverage_pct,
                            )}
                          </p>
                        </li>
                      ))}
                    </ul>
                    <div className="hidden overflow-x-auto sm:block">
                      <table className="w-full min-w-[28rem] border-collapse text-left text-xs text-slate-700">
                        <caption className="sr-only">Månedlig datadekning for analyserte løpeturer</caption>
                        <thead>
                          <tr className="border-b border-slate-200 text-slate-500">
                            <th className="py-1 pr-2 font-medium">Måned</th>
                            <th className="py-1 pr-2 font-medium">Antall analyserte løpeturer</th>
                            <th className="py-1 pr-2 font-medium">FIT-dekning</th>
                            <th className="py-1 pr-2 font-medium">LT2-dekning</th>
                            <th className="py-1 font-medium">Brukbare målinger</th>
                          </tr>
                        </thead>
                        <tbody>
                          {months.map((row: ThresholdTimeMonthlyCoverage) => (
                            <tr key={row.month} className="border-b border-slate-100">
                              <td className="py-1 pr-2">
                                {row.month}
                                {row.partial_month ? <span className="mt-0.5 block text-slate-500">Delvis måned</span> : null}
                              </td>
                              <td className="py-1 pr-2 tabular-nums">{row.running_activity_count}</td>
                              <td className="py-1 pr-2 tabular-nums">
                                {monthShare(row.fit_available_count, row.running_activity_count, row.fit_coverage_pct)}
                              </td>
                              <td className="py-1 pr-2 tabular-nums">
                                {monthShare(
                                  row.historical_lt2_available_count,
                                  row.running_activity_count,
                                  row.historical_lt2_coverage_pct,
                                )}
                              </td>
                              <td className="py-1 tabular-nums">
                                {monthShare(
                                  row.usable_measurement_count,
                                  row.running_activity_count,
                                  row.usable_measurement_coverage_pct,
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <p className="mt-1 text-slate-500">
                      {diagnostics.monthly_coverage_scope
                        || "Oversikten gjelder bare aktiviteter i belastningsperiodene. Delvis inkluderte måneder er ikke fullstendige kalendermåneder."}
                    </p>
                  </div>
                )
              ) : null}
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}

function observationNote(group: ThresholdTimeDoseResponseGroup) {
  if (group.data_quality === "SINGLE_OBSERVATION") return "Én enkelt periode";
  if (group.data_quality === "VERY_LIMITED") return "Svært begrenset grunnlag";
  if (group.data_quality === "LIMITED") return "Få observasjoner";
  return null;
}

function confoundingText(association: SpeedResponseAssociation) {
  const rho = association.spearman_rho;
  if (rho == null) return "Samvariasjon med samlet treningsbelastning kunne ikke vurderes.";
  const signed = `${rho > 0 ? "+" : rho < 0 ? "−" : ""}${formatNbNumber(Math.abs(rho), 2)}`;
  if (!association.high_load_confounding_risk) {
    return `Samvariasjonen med samlet treningsbelastning er ${signed}.`;
  }
  if (rho > 0) {
    return `Perioder med flere minutter nær terskelpuls hadde også høyere samlet treningsbelastning (${signed}). Det er vanskelig å skille betydningen av disse.`;
  }
  return `Perioder med flere minutter nær terskelpuls hadde også lavere samlet treningsbelastning (${signed}). Det er vanskelig å skille betydningen av disse.`;
}

export default function ThresholdTimeDoseResponse({ payload }: ThresholdTimeDoseResponseProps) {
  const doseResponse: ThresholdTimeDoseResponsePayload | null | undefined = payload?.dose_response;
  const populated = (doseResponse?.groups || []).filter((group) => group.block_count > 0);

  return (
    <section className="mt-3 rounded-md border border-slate-200 bg-slate-50 px-3 py-3" data-testid="threshold-time-dose-response">
      <h3 className="text-sm font-medium text-slate-900">Fremgang ved ulik tid nær terskelpuls</h3>
      {METHOD_TEXT.map((text) => (
        <p key={text} className="mt-1 text-xs text-slate-600">
          {text}
        </p>
      ))}
      <p className="mt-1 text-xs text-slate-500">
        Gruppegrensene er beskrivende kategorier, ikke anbefalte treningsdoser. Resultatet er ikke en dokumentert optimal terskeldose.
      </p>

      {payload ? (
        <div className="mt-2 space-y-1 text-xs text-slate-700">
          <p>Relevante løpeaktiviteter: {payload.running_activity_count}</p>
          <p>Andel med FIT-tidsserie: {formatCoverage(payload.fit_coverage_pct)}</p>
          <p>Andel med historisk LT2: {formatCoverage(payload.historical_lt2_coverage_pct)}</p>
          <p>Samlet pulsdekning: {formatCoverage(payload.hr_coverage_pct)}</p>
          <p>
            Gyldige analyseblokker: {payload.valid_block_count} av {payload.possible_block_count}
          </p>
        </div>
      ) : null}

      {!doseResponse || populated.length === 0 ? (
        <p className="mt-2 text-xs text-slate-700">Ingen godkjente analyseperioder kan grupperes etter registrert tid nær terskelpuls.</p>
      ) : (
        <div className="mt-2 overflow-x-auto">
          <table className="w-full min-w-[32rem] border-collapse text-left text-xs text-slate-700">
            <caption className="sr-only">Median endring i løpsfart ved ulik tid nær terskelpuls</caption>
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-1 pr-2 font-medium">Minutter per uke</th>
                <th className="py-1 pr-2 font-medium">Antall perioder</th>
                <th className="py-1 pr-2 font-medium">Median ukentlig TSS</th>
                <th className="py-1 pr-2 font-medium">Median fremgang</th>
                <th className="py-1 font-medium">Perioder med fremgang</th>
              </tr>
            </thead>
            <tbody>
              {populated.map((group) => (
                <tr key={group.group_id} className="border-b border-slate-100">
                  <td className="py-1 pr-2">
                    {groupLabel(group.group_id)}
                    {observationNote(group) ? (
                      <span className="mt-0.5 block text-slate-500">{observationNote(group)}</span>
                    ) : null}
                  </td>
                  <td className="py-1 pr-2 tabular-nums">{group.block_count}</td>
                  <td className="py-1 pr-2 tabular-nums">
                    {group.median_weekly_tss == null ? "—" : formatNbNumber(group.median_weekly_tss, 0)}
                  </td>
                  <td className="py-1 pr-2 tabular-nums">
                    {group.median_speed_change_pct == null ? "—" : formatSignedPercent(group.median_speed_change_pct)}
                  </td>
                  <td className="py-1 tabular-nums">
                    {group.improved_block_count} av {group.block_count}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {populated.some((group) => group.block_count < 3) ? (
        <p className="mt-2 text-xs text-slate-600">
          Det er foreløpig få sammenlignbare perioder. Enkeltperioder kan påvirke resultatet betydelig.
        </p>
      ) : null}

      {payload?.load_confounding ? (
        <p className="mt-2 text-xs text-slate-700">{confoundingText(payload.load_confounding)}</p>
      ) : null}

      {payload ? <CoverageDiagnostics diagnostics={payload.coverage_diagnostics} /> : null}
      <IntensityDistributionResponseView
        response={payload?.intensity_distribution_response}
        patternResponse={payload?.intensity_pattern_response}
        sensitivity={payload?.lt1_sensitivity}
      />
    </section>
  );
}
