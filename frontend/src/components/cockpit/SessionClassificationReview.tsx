"use client";

import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { IntervalWorkSummary } from "@/components/cockpit/IntervalWorkSummary";
import { sessionClassificationApi } from "@/dashboard/sessionClassificationApi";
import {
  SESSION_SOURCE_LABELS,
  SESSION_TYPE_LABELS,
  type SessionClassificationPayload,
} from "@/types/sessionClassification";

function labelFor(sessionType: string | null | undefined): string {
  if (!sessionType || sessionType === "unknown") return "Ikke klassifisert";
  return SESSION_TYPE_LABELS[sessionType] || sessionType;
}

function scoreText(score: number | null): string | null {
  if (score === null || Number.isNaN(score)) return null;
  return score.toFixed(2).replace(".", ",");
}

function explanation(evidence: string[] | null): string | null {
  if (!evidence || evidence.length === 0) return null;
  if (evidence.includes("missing_historical_thresholds")) {
    return "Historiske terskler mangler for aktivitetsdatoen, så den automatiske vurderingen er ikke et sikkert resultat.";
  }
  return "Klassifiseringen bygger på puls, treningsbelastning og eventuell intervallstruktur.";
}

export function SessionClassificationReview({ activityId }: { activityId: string }) {
  const queryClient = useQueryClient();
  const [payload, setPayload] = useState<SessionClassificationPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [editing, setEditing] = useState(false);
  const [chosen, setChosen] = useState("");
  const [showDetails, setShowDetails] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    sessionClassificationApi
      .get(activityId)
      .then((next) => {
        if (cancelled) return;
        setPayload(next);
        setChosen(next.manual_session_type || next.session_types[0] || "");
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          const message = err instanceof Error ? err.message : "Kunne ikke lese øktklassifiseringen";
          setError(
            message === "activity is not a run"
              ? "Øktklassifisering gjelder utendørs løping. Denne aktiviteten klassifiseres ikke automatisk."
              : message,
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, [activityId]);

  const save = async (decision: "confirm" | "correct") => {
    if (!payload) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const next = await sessionClassificationApi.save(activityId, {
        decision,
        session_type: decision === "correct" ? chosen : undefined,
        expected_automatic_session_type: payload.automatic_session_type,
        expected_classifier_version: payload.classifier_version,
      });
      setPayload(next);
      setEditing(false);
      setNotice("Vurderingen er lagret.");
      await queryClient.invalidateQueries({ queryKey: ["analysis"] });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Kunne ikke lagre vurderingen.");
    } finally {
      setSaving(false);
    }
  };

  const reset = async () => {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const next = await sessionClassificationApi.reset(activityId);
      setPayload(next);
      setEditing(false);
      setChosen(next.manual_session_type || next.session_types[0] || "");
      setNotice("Vurderingen er tilbakestilt.");
      await queryClient.invalidateQueries({ queryKey: ["analysis"] });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Kunne ikke tilbakestille vurderingen.");
    } finally {
      setSaving(false);
    }
  };

  if (!payload && !error) {
    return <p className="text-sm text-slate-600">Laster øktklassifisering…</p>;
  }

  const automaticMissing = !payload || payload.automatic_session_type === "unknown";
  const score = payload ? scoreText(payload.automatic_confidence) : null;
  const source = payload?.interval_structure_source
    ? SESSION_SOURCE_LABELS[payload.interval_structure_source] || payload.interval_structure_source
    : null;
  const reviewed = payload?.review_status === "CONFIRMED" || payload?.review_status === "CORRECTED";

  return (
    <div className="space-y-3">
      {payload ? (
        <>
          {automaticMissing ? (
            <p>
              Appen har ikke tilstrekkelig grunnlag til å klassifisere økten. Du kan registrere
              økttypen manuelt.
            </p>
          ) : reviewed ? null : (
            <p>Automatisk vurdering: {labelFor(payload.automatic_session_type)}</p>
          )}
          {score ? (
            <p>
              Klassifiseringsscore: {score}
              <span className="mt-1 block text-xs text-slate-500">
                Scoren er en intern klassifiseringsverdi, ikke en kalibrert sannsynlighet.
              </span>
            </p>
          ) : null}
          {source ? <p>Datakilde: {source}</p> : null}
          {payload.detected_work_repeats !== null ? (
            <p>Arbeidsdrag: {payload.detected_work_repeats}</p>
          ) : null}
          {payload.interval_work_summary ? <IntervalWorkSummary summary={payload.interval_work_summary} /> : null}
          {explanation(payload.classification_evidence) ? (
            <p className="text-xs text-slate-600">{explanation(payload.classification_evidence)}</p>
          ) : null}
          {reviewed ? (
            <div className="rounded-lg bg-slate-50 px-3 py-2">
              <p>Din vurdering: {labelFor(payload.manual_session_type)}</p>
              <p>Automatisk vurdering: {labelFor(payload.automatic_session_type)}</p>
              {payload.predicted_session_type_at_review &&
              payload.predicted_session_type_at_review !== payload.automatic_session_type ? (
                <p className="text-xs text-slate-600">
                  Automatisk vurdering ved lagring: {labelFor(payload.predicted_session_type_at_review)}
                </p>
              ) : null}
              <p>
                Status: {payload.review_status === "CONFIRMED" ? "Bekreftet av deg" : "Korrigert manuelt"}
              </p>
            </div>
          ) : null}
          <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
            {!automaticMissing ? (
              <button
                type="button"
                disabled={saving}
                onClick={() => void save("confirm")}
                className="rounded-md bg-slate-900 px-3 py-2 text-sm text-white"
              >
                Bekreft klassifisering
              </button>
            ) : null}
            <button
              type="button"
              disabled={saving}
              onClick={() => setEditing((open) => !open)}
              className="rounded-md bg-white px-3 py-2 text-sm text-slate-800 ring-1 ring-slate-200"
            >
              Endre økttype
            </button>
            {reviewed ? (
              <button
                type="button"
                disabled={saving}
                onClick={() => void reset()}
                className="rounded-md bg-white px-3 py-2 text-sm text-slate-800 ring-1 ring-slate-200"
              >
                Tilbakestill
              </button>
            ) : null}
          </div>
          {editing ? (
            <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
              <label className="text-xs text-slate-600">
                Økttype
                <select
                  className="mt-1 w-full rounded-md border border-slate-200 px-2 py-2 text-sm sm:w-64"
                  value={chosen}
                  onChange={(event) => setChosen(event.target.value)}
                >
                  {payload.session_types.map((value) => (
                    <option key={value} value={value}>
                      {labelFor(value)}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                disabled={saving || !chosen}
                onClick={() => void save("correct")}
                className="rounded-md bg-slate-900 px-3 py-2 text-sm text-white"
              >
                Lagre økttype
              </button>
            </div>
          ) : null}
          <button
            type="button"
            className="text-xs font-medium underline"
            onClick={() => setShowDetails((open) => !open)}
          >
            {showDetails ? "Skjul detaljer" : "Vis detaljer"}
          </button>
          {showDetails ? (
            <dl className="grid gap-1 text-xs text-slate-600 sm:grid-cols-2">
              <div>Intervallkvalitet: {payload.interval_structure_quality || "Ikke tilgjengelig"}</div>
              <div>Intensitetsklasse: {payload.interval_intensity_class || "Ikke tilgjengelig"}</div>
              <div>Algoritmeversjon: {payload.classifier_version}</div>
              {payload.classifier_version_at_review ? (
                <div>Versjon ved vurdering: {payload.classifier_version_at_review}</div>
              ) : null}
              {payload.classification_evidence && payload.classification_evidence.length > 0 ? (
                <div className="sm:col-span-2">Grunnlag: {payload.classification_evidence.join(" · ")}</div>
              ) : null}
            </dl>
          ) : null}
        </>
      ) : null}
      {notice ? <p className="text-xs text-emerald-800">{notice}</p> : null}
      {error ? <p className="text-xs text-red-700">{error}</p> : null}
    </div>
  );
}
