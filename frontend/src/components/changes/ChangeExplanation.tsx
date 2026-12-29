"use client";

import { useState } from "react";

export interface ChangeExplanationPayload {
  event_id?: string;
  explanation?: string;
  cause_status?: string;
  cause_category?: string;
  previous_value?: number | null;
  new_value?: number | null;
  previous_text?: string | null;
  new_text?: string | null;
  unit?: string | null;
  period?: string | null;
  analysis_start?: string | null;
  analysis_end?: string | null;
  comparable?: boolean;
  notify?: boolean;
  previous_algorithm?: string | null;
  new_algorithm?: string | null;
  result_type?: string | null;
  achieved_at?: string | null;
  detected_at?: string | null;
  causes?: Array<{
    category?: string;
    source_kind?: string;
    source_ref?: string | null;
    affected_start?: string | null;
    affected_end?: string | null;
  }>;
}

const STATUS_LABELS: Record<string, string> = {
  confirmed: "Bekreftet årsak",
  partial: "Delvis kjent årsak",
  unknown: "Ukjent årsak",
};

export function ChangeExplanation({ change }: { change?: ChangeExplanationPayload | null }) {
  const [open, setOpen] = useState(false);
  if (!change?.explanation) return null;
  const comparable = change.comparable !== false;
  const before = change.previous_text || (change.previous_value != null ? String(change.previous_value) : null);
  const after = change.new_text || (change.new_value != null ? String(change.new_value) : null);

  return (
    <div className="mt-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700">
      <p>{change.explanation}</p>
      {comparable && change.result_type !== "record" && before && after && before !== after ? (
        <p className="mt-1 text-xs text-slate-600">
          {before} → {after}
          {change.unit ? ` ${change.unit}` : ""}
        </p>
      ) : null}
      {!comparable ? (
        <p className="mt-1 text-xs text-slate-600">Verdiene kan ikke sammenlignes direkte.</p>
      ) : null}
      <button
        type="button"
        className="mt-2 text-xs font-medium text-slate-900 underline"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {open ? "Skjul detaljer" : "Se hva som endret seg"}
      </button>
      {open ? (
        <dl className="mt-2 space-y-1 text-xs text-slate-600">
          <div>
            <dt className="inline font-medium">Årsaksstatus: </dt>
            <dd className="inline">{STATUS_LABELS[change.cause_status || ""] || "Ukjent årsak"}</dd>
          </div>
          {change.period || change.analysis_start ? (
            <div>
              <dt className="inline font-medium">Periode: </dt>
              <dd className="inline">
                {change.period || ""} {change.analysis_start || ""}–{change.analysis_end || ""}
              </dd>
            </div>
          ) : null}
          {change.achieved_at ? (
            <div>
              <dt className="inline font-medium">Oppnådd: </dt>
              <dd className="inline">{change.achieved_at}</dd>
            </div>
          ) : null}
          {change.detected_at ? (
            <div>
              <dt className="inline font-medium">Oppdaget: </dt>
              <dd className="inline">{change.detected_at}</dd>
            </div>
          ) : null}
          <div>
            <dt className="inline font-medium">Beregningsversjon: </dt>
            <dd className="inline">{change.previous_algorithm || "ukjent"} → {change.new_algorithm || "ukjent"}</dd>
          </div>
          {(change.causes || []).map((cause, index) => (
            <div key={`${cause.source_ref || cause.category}-${index}`}>
              <dt className="inline font-medium">Kilde: </dt>
              <dd className="inline">
                {cause.source_kind || "ukjent"}
                {cause.source_ref ? ` · ${cause.source_ref}` : ""}
                {cause.affected_start ? ` · ${cause.affected_start}–${cause.affected_end || cause.affected_start}` : ""}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
}
