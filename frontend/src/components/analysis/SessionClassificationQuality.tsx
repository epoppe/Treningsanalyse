"use client";

import Link from "next/link";
import { useState } from "react";
import { AnalysisError, AnalysisSkeleton } from "@/components/analysis/ui";
import { useSessionClassificationQuality } from "@/hooks/useAnalysisWorkspace";
import type {
  SessionClassificationConfusion,
  SessionClassificationDataVolume,
  SessionClassificationQualityPayload,
} from "@/types/analysis";
import { SESSION_TYPE_LABELS } from "@/types/sessionClassification";

const MONTH_OPTIONS = [3, 6, 12, 24, 36] as const;
const DEFAULT_MONTHS = 36;
const LIMITED_TYPE_REVIEWS = 5;
const MAX_CONFUSIONS = 5;

const MONTH_NAMES = [
  "januar",
  "februar",
  "mars",
  "april",
  "mai",
  "juni",
  "juli",
  "august",
  "september",
  "oktober",
  "november",
  "desember",
];

const DATA_VOLUME_LABELS: Record<SessionClassificationDataVolume, string> = {
  NO_DATA: "Ingen vurderinger",
  VERY_LIMITED: "Svært få vurderinger",
  LIMITED: "Begrenset datagrunnlag",
  MODERATE: "Moderat datagrunnlag",
  EXTENSIVE: "Omfattende datagrunnlag",
};

const COUNT_NOUNS: Record<string, { one: string; many: string }> = {
  recovery_run: { one: "restitusjonsøkt", many: "restitusjonsøkter" },
  easy_aerobic: { one: "rolig løpetur", many: "rolige løpeturer" },
  long_aerobic: { one: "langtur", many: "langturer" },
  steady: { one: "moderat løpetur", many: "moderate løpeturer" },
  tempo: { one: "tempoløp", many: "tempoløp" },
  threshold: { one: "terskeløkt", many: "terskeløkter" },
  vo2_intervals: { one: "VO2-intervalløkt", many: "VO2-intervalløkter" },
  anaerobic: { one: "anaerob økt", many: "anaerobe økter" },
  race: { one: "konkurranse", many: "konkurranser" },
  mixed: { one: "blandet økt", many: "blandede økter" },
  unknown: { one: "ukjent økt", many: "ukjente økter" },
};

export function sessionTypeLabel(sessionType: string) {
  if (sessionType === "unknown") return "Ukjent";
  return SESSION_TYPE_LABELS[sessionType] || sessionType;
}

export function formatNumber(value: number, digits = 0) {
  return new Intl.NumberFormat("nb-NO", {
    maximumFractionDigits: digits,
    minimumFractionDigits: digits,
  }).format(value);
}

export function formatPercentPoints(value: number | null | undefined) {
  if (value == null) return "—";
  return `${formatNumber(value, Number.isInteger(value) ? 0 : 1)} %`;
}

export function recallToPercent(recall: number | null | undefined) {
  if (recall == null) return null;
  return recall * 100;
}

export function formatDateNb(iso: string) {
  const [year, month, day] = iso.split("-").map(Number);
  if (!year || !month || !day || !MONTH_NAMES[month - 1]) return iso;
  return `${day}. ${MONTH_NAMES[month - 1]} ${year}`;
}

export function confusionSentence(item: SessionClassificationConfusion) {
  const nouns = COUNT_NOUNS[item.manual_session_type] || {
    one: sessionTypeLabel(item.manual_session_type).toLowerCase(),
    many: sessionTypeLabel(item.manual_session_type).toLowerCase(),
  };
  const noun = item.count === 1 ? nouns.one : nouns.many;
  const predictedLabel = sessionTypeLabel(item.predicted_session_type);
  const predicted =
    item.predicted_session_type === "unknown"
      ? "ukjent"
      : /^[A-ZÆØÅ]{2,}/.test(predictedLabel)
        ? predictedLabel
        : predictedLabel.replace(/^./, (char) => char.toLowerCase());
  return `${item.count} ${noun} ble klassifisert som ${predicted}.`;
}

function formatScoreBound(value: number) {
  return formatNumber(value, 2);
}

function binLabel(lower: number, upper: number) {
  return `${formatScoreBound(lower)}–${formatScoreBound(upper)}`;
}

function hasFlag(flags: string[], flag: string) {
  return flags.includes(flag);
}

function warningNotes(data: SessionClassificationQualityPayload) {
  const notes: string[] = [];
  if (hasFlag(data.quality_flags, "LOW_REVIEW_COVERAGE")) {
    notes.push("Resultatet bygger på en begrenset andel av løpeturene dine.");
  }
  if (
    hasFlag(data.quality_flags, "POSSIBLE_SELECTION_BIAS") ||
    hasFlag(data.quality_flags, "MANY_CORRECTIONS_FEW_CONFIRMATIONS")
  ) {
    notes.push(
      "Hvis du hovedsakelig korrigerer feil, kan samsvaret bli lavere enn det er for alle løpeturene dine.",
    );
  }
  if (hasFlag(data.quality_flags, "MIXED_CLASSIFIER_VERSIONS")) {
    notes.push("Resultatet inkluderer vurderinger fra flere versjoner av klassifiseringen.");
  }
  return notes;
}

function comparableBasis(data: SessionClassificationQualityPayload) {
  return data.comparable_review_count > 0 || data.known_prediction_count + data.unknown_prediction_count > 0;
}

function KeyFigure({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail?: string;
}) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-3">
      <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-1 text-xl font-semibold tabular-nums text-slate-900">{value}</p>
      {detail ? <p className="mt-1 text-xs text-slate-600">{detail}</p> : null}
    </div>
  );
}

function PeriodControls({
  months,
  onChange,
}: {
  months: (typeof MONTH_OPTIONS)[number];
  onChange: (months: (typeof MONTH_OPTIONS)[number]) => void;
}) {
  return (
    <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Historikklengde for klassifiseringssamsvar">
      {MONTH_OPTIONS.map((option) => (
        <button
          key={option}
          type="button"
          onClick={() => onChange(option)}
          aria-pressed={months === option}
          className={`rounded-md px-2 py-1 text-xs ${
            months === option ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"
          }`}
        >
          {option} mnd
        </button>
      ))}
    </div>
  );
}

function ActivitiesLink() {
  return (
    <Link
      href="/aktiviteter"
      className="mt-3 inline-flex rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white"
    >
      Gå til aktiviteter
    </Link>
  );
}

export default function SessionClassificationQuality() {
  const [months, setMonths] = useState<(typeof MONTH_OPTIONS)[number]>(DEFAULT_MONTHS);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const query = useSessionClassificationQuality(months);

  if (query.isLoading) return <AnalysisSkeleton className="h-64" />;
  if (query.isError) {
    return (
      <AnalysisError
        title="Kunne ikke hente samsvar for økttyper"
        description={query.error instanceof Error ? query.error.message : undefined}
        onRetry={() => query.refetch()}
      />
    );
  }

  const data = query.data;
  if (!data) {
    return (
      <AnalysisError
        title="Kunne ikke hente samsvar for økttyper"
        onRetry={() => query.refetch()}
      />
    );
  }

  const noActivities = data.total_running_activity_count === 0;
  const noReviews = data.reviewed_activity_count === 0;
  const known = data.known_prediction_count;
  const unknown = data.unknown_prediction_count;
  const missing = data.missing_prediction_count;
  const comparable = comparableBasis(data);
  const reviewedTypes = data.per_session_type.filter((item) => item.actual_count > 0);
  const confusions = data.common_confusions.slice(0, MAX_CONFUSIONS);
  const unknownItems = data.unknown_predictions.slice(0, MAX_CONFUSIONS);
  const notes = warningNotes(data);
  const fewReviews = !noReviews && (data.data_volume === "VERY_LIMITED" || data.data_volume === "LIMITED");

  const agreementValue = formatPercentPoints(data.agreement_pct);
  const agreementDetail =
    known > 0
      ? `${data.matched_count} av ${known} klassifiserte økter`
      : data.agreement_pct == null
        ? "Samsvar kan ikke beregnes uten kjente automatiske prediksjoner"
        : undefined;

  const matrixManual = data.confusion_matrix.manual_session_types.filter((manual) => {
    const row = data.confusion_matrix.counts[manual] || {};
    return Object.values(row).some((count) => count > 0);
  });
  const matrixPredicted = data.confusion_matrix.predicted_session_types.filter((predicted) => {
    const used = matrixManual.some((manual) => (data.confusion_matrix.counts[manual]?.[predicted] || 0) > 0);
    if (predicted === "unknown") return used || unknown > 0;
    return used;
  });

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <h2 className="text-sm font-semibold text-slate-900">Hvor godt kjenner appen treningen din?</h2>
      <p className="mt-1 text-xs text-slate-500">
        Viser hvor ofte den automatiske økttypen samsvarer med din egen vurdering.
      </p>
      <PeriodControls months={months} onChange={setMonths} />
      <p className="mt-2 text-xs text-slate-500">
        {data.months} måneder · {formatDateNb(data.start_date)} – {formatDateNb(data.end_date)}
      </p>
      <p className="mt-1 text-xs text-slate-500">{DATA_VOLUME_LABELS[data.data_volume]}</p>

      {noActivities ? (
        <div className="mt-3 rounded-lg border border-dashed border-slate-300 px-3 py-4" role="status">
          <p className="text-sm font-medium text-slate-800">Ingen løpeturer i perioden</p>
          <p className="mt-1 text-xs text-slate-500">
            Når det finnes løpeturer, kan du bekrefte eller korrigere økttypen og senere se samsvaret her.
          </p>
          <ActivitiesLink />
        </div>
      ) : null}

      {!noActivities && noReviews ? (
        <div className="mt-3 rounded-lg border border-dashed border-slate-300 px-3 py-4" role="status">
          <p className="text-sm font-medium text-slate-800">Begynn å vurdere treningstypene dine</p>
          <p className="mt-1 text-xs text-slate-500">
            Bekreft eller korriger økttypen på løpeturene dine. Etter hvert kan du se hvor godt den
            automatiske klassifiseringen samsvarer med dine egne vurderinger.
          </p>
          <p className="mt-2 text-xs text-slate-600">
            {data.reviewed_activity_count} av {data.total_running_activity_count} løpeturer er vurdert
          </p>
          <ActivitiesLink />
        </div>
      ) : null}

      {!noReviews ? (
        <>
          {notes.length > 0 ? (
            <ul className="mt-3 space-y-1 text-xs text-slate-600">
              {notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          ) : null}

          {fewReviews ? (
            <p className="mt-2 text-xs text-slate-600">
              Bekreft gjerne også økter som allerede er riktig klassifisert. Det gir et bedre
              sammenligningsgrunnlag.
            </p>
          ) : null}

          <div className="mt-3 grid gap-2 md:grid-cols-3">
            <KeyFigure label="Samsvar" value={agreementValue} detail={agreementDetail} />
            <KeyFigure
              label="Vurderte økter"
              value={`${data.reviewed_activity_count} av ${data.total_running_activity_count} løpeturer`}
            />
            <KeyFigure label="Vurderingsdekning" value={formatPercentPoints(data.review_coverage_pct)} />
          </div>

          {known === 0 && unknown > 0 && missing === 0 ? (
            <p className="mt-3 text-xs text-slate-600">
              Ingen kjente automatiske prediksjoner. Algoritmen lagret bare ukjent økttype for de vurderte øktene.
            </p>
          ) : null}
          {known === 0 && unknown === 0 ? (
            <p className="mt-3 text-xs text-slate-600">
              Manglende sammenligningsgrunnlag. De vurderte øktene mangler lagret automatisk prediksjon.
            </p>
          ) : null}
          {known === 0 && unknown > 0 && missing > 0 ? (
            <p className="mt-3 text-xs text-slate-600">
              Ingen kjente automatiske prediksjoner. Noen vurderte økter er ukjente, og andre mangler lagret prediksjon.
            </p>
          ) : null}

          <div className="mt-4">
            <h3 className="text-sm font-semibold text-slate-900">Samsvar per treningstype</h3>
            <p className="mt-1 text-xs text-slate-500">
              Andelen økter du har kategorisert som denne typen, som algoritmen identifiserte riktig.
            </p>
            {reviewedTypes.length === 0 ? (
              <p className="mt-2 text-xs text-slate-600">Ingen manuelt vurderte økttyper å vise.</p>
            ) : (
              <ul className="mt-3 space-y-3">
                {reviewedTypes.map((item) => {
                  const recallPct = recallToPercent(item.recall);
                  const limited = item.actual_count < LIMITED_TYPE_REVIEWS;
                  const width = recallPct == null ? 0 : Math.max(0, Math.min(100, recallPct));
                  const label = sessionTypeLabel(item.session_type);
                  const valueText =
                    recallPct == null
                      ? "Samsvar mangler"
                      : `${formatPercentPoints(recallPct)} – ${item.true_positive} av ${item.actual_count} økter`;
                  return (
                    <li key={item.session_type}>
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <p className="text-sm text-slate-800">{label}</p>
                        <p className="text-xs tabular-nums text-slate-700">{valueText}</p>
                      </div>
                      <div
                        className="mt-1 h-2 rounded bg-slate-100"
                        role="meter"
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-valuenow={recallPct == null ? undefined : Math.round(width)}
                        aria-label={`${label}: ${valueText}`}
                      >
                        <div
                          className={`h-2 rounded ${limited ? "bg-slate-400" : "bg-slate-700"}`}
                          style={{ width: `${width}%` }}
                        />
                      </div>
                      {limited ? <p className="mt-1 text-[11px] text-slate-500">Begrenset datagrunnlag</p> : null}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="mt-4">
            <h3 className="text-sm font-semibold text-slate-900">Vanligste forvekslinger</h3>
            {comparable && confusions.length === 0 && unknownItems.length === 0 ? (
              <p className="mt-2 text-xs text-slate-600">
                Ingen registrerte forvekslinger blant sammenlignbare økter.
              </p>
            ) : null}
            {confusions.length > 0 ? (
              <ul className="mt-2 space-y-2">
                {confusions.map((item) => (
                  <li key={`${item.manual_session_type}-${item.predicted_session_type}`} className="text-xs text-slate-700">
                    <p>{confusionSentence(item)}</p>
                    {item.percentage_of_manual_type != null ? (
                      <p className="text-slate-500">
                        {formatPercentPoints(item.percentage_of_manual_type)} av øktene du vurderte som{" "}
                        {sessionTypeLabel(item.manual_session_type).toLowerCase()}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : null}
            {unknownItems.length > 0 ? (
              <div className="mt-3">
                <p className="text-xs font-medium text-slate-700">Automatisk ukjent</p>
                <ul className="mt-1 space-y-1">
                  {unknownItems.map((item) => (
                    <li
                      key={`unknown-${item.manual_session_type}`}
                      className="text-xs text-slate-700"
                    >
                      {confusionSentence(item)}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {!comparable ? (
              <p className="mt-2 text-xs text-slate-600">
                Forvekslinger vises når vurderte økter har en lagret automatisk prediksjon.
              </p>
            ) : null}
          </div>

          <div className="mt-4">
            <button
              type="button"
              className="text-xs font-medium text-slate-700 underline"
              aria-expanded={detailsOpen}
              onClick={() => setDetailsOpen((open) => !open)}
            >
              {detailsOpen ? "Skjul klassifiseringsdetaljer" : "Vis klassifiseringsdetaljer"}
            </button>
            {detailsOpen ? (
              <div className="mt-3 space-y-4">
                <section>
                  <h3 className="text-sm font-semibold text-slate-900">Fullstendig samsvar</h3>
                  <dl className="mt-2 grid gap-2 text-xs text-slate-700 sm:grid-cols-2">
                    <div>
                      <dt className="text-slate-500">Samsvar blant kjente prediksjoner</dt>
                      <dd className="tabular-nums">{formatPercentPoints(data.agreement_pct)}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Samsvar inklusive ukjente prediksjoner</dt>
                      <dd className="tabular-nums">{formatPercentPoints(data.end_to_end_agreement_pct)}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Kjente prediksjoner</dt>
                      <dd className="tabular-nums">{data.known_prediction_count}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Ukjente prediksjoner</dt>
                      <dd className="tabular-nums">{data.unknown_prediction_count}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Manglende prediksjoner</dt>
                      <dd className="tabular-nums">{data.missing_prediction_count}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Bekreftet</dt>
                      <dd className="tabular-nums">{data.confirmed_count}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Korrigert</dt>
                      <dd className="tabular-nums">{data.corrected_count}</dd>
                    </div>
                  </dl>
                  <p className="mt-2 text-xs text-slate-500">
                    Samsvar blant kjente prediksjoner bruker bare vurderte økter der algoritmen lagret en
                    kjent økttype. Samsvar inklusive ukjente prediksjoner tar også med økter algoritmen ikke
                    klarte å klassifisere. Manglende lagret prediksjon inngår i ingen av disse målene.
                  </p>
                </section>

                <section>
                  <h3 className="text-sm font-semibold text-slate-900">Forvekslingsmatrise</h3>
                  <p className="mt-1 text-xs text-slate-500">
                    Rader er din registrerte økttype. Kolonner er automatisk økttype.
                  </p>
                  {matrixManual.length === 0 ? (
                    <p className="mt-2 text-xs text-slate-600">Ingen sammenlignbare vurderinger i matrisen.</p>
                  ) : (
                    <div className="mt-2 overflow-x-auto">
                      <table className="min-w-full border-collapse text-xs">
                        <caption className="sr-only">
                          Forvekslingsmatrise med manuell økttype i rader og automatisk økttype i kolonner
                        </caption>
                        <thead>
                          <tr>
                            <th scope="col" className="px-2 py-1 text-left font-medium text-slate-500">
                              Manuell \ Automatisk
                            </th>
                            {matrixPredicted.map((predicted) => (
                              <th
                                key={predicted}
                                scope="col"
                                className="px-2 py-1 text-right font-medium text-slate-500"
                              >
                                {sessionTypeLabel(predicted)}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {matrixManual.map((manual) => (
                            <tr key={manual}>
                              <th scope="row" className="px-2 py-1 text-left font-medium text-slate-700">
                                {sessionTypeLabel(manual)}
                              </th>
                              {matrixPredicted.map((predicted) => {
                                const count = data.confusion_matrix.counts[manual]?.[predicted] || 0;
                                const diagonal = manual === predicted;
                                return (
                                  <td
                                    key={`${manual}-${predicted}`}
                                    className={`px-2 py-1 text-right tabular-nums ${
                                      diagonal ? "bg-slate-200 font-semibold text-slate-900" : "text-slate-700"
                                    }`}
                                  >
                                    {count}
                                  </td>
                                );
                              })}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>

                <section>
                  <h3 className="text-sm font-semibold text-slate-900">Klassifiseringsscore</h3>
                  <p className="mt-1 text-xs text-slate-500">
                    Scoren uttrykker algoritmens interne vurdering. Den er ikke en kalibrert sannsynlighet.
                  </p>
                  <div className="mt-2 overflow-x-auto">
                    <table className="min-w-full border-collapse text-xs">
                      <thead>
                        <tr>
                          <th scope="col" className="px-2 py-1 text-left font-medium text-slate-500">
                            Scoreintervall
                          </th>
                          <th scope="col" className="px-2 py-1 text-right font-medium text-slate-500">
                            Antall vurderte økter
                          </th>
                          <th scope="col" className="px-2 py-1 text-right font-medium text-slate-500">
                            Observert samsvar
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.confidence_bins.map((bin) => (
                          <tr key={`${bin.lower_bound}-${bin.upper_bound}`}>
                            <td className="px-2 py-1 text-slate-700">
                              {binLabel(bin.lower_bound, bin.upper_bound)}
                            </td>
                            <td className="px-2 py-1 text-right tabular-nums text-slate-700">
                              {bin.activity_count} økter
                            </td>
                            <td className="px-2 py-1 text-right tabular-nums text-slate-700">
                              {bin.activity_count === 0
                                ? "—"
                                : formatPercentPoints(bin.observed_agreement_pct)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>

                <section>
                  <h3 className="text-sm font-semibold text-slate-900">Algoritmeversjoner</h3>
                  {data.classifier_versions.length === 0 &&
                  (data.missing_classifier_version_count || 0) === 0 ? (
                    <p className="mt-2 text-xs text-slate-600">Ingen lagrede algoritmeversjoner.</p>
                  ) : (
                    <ul className="mt-2 space-y-1 text-xs text-slate-700">
                      {data.classifier_versions.map((version) => (
                        <li key={version.classifier_version}>
                          {version.classifier_version}: {version.activity_count} vurderinger, samsvar{" "}
                          {formatPercentPoints(version.agreement_pct)}
                        </li>
                      ))}
                      {(data.missing_classifier_version_count || 0) > 0 ? (
                        <li>
                          Uten lagret versjon: {data.missing_classifier_version_count} vurderinger, samsvar{" "}
                          {formatPercentPoints(data.missing_classifier_version_agreement_pct)}
                        </li>
                      ) : null}
                    </ul>
                  )}
                  <p className="mt-2 text-xs text-slate-500">
                    Versjonene vises uten rangering. En versjon regnes ikke som bedre enn en annen ut fra disse tallene.
                  </p>
                </section>
              </div>
            ) : null}
          </div>
        </>
      ) : null}
    </section>
  );
}
