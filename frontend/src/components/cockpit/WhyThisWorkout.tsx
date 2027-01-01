"use client";

import type { DecisionExplanation, DecisionReason, TodayDashboardPayload } from "@/types/today";
import { useDecisionHistoricalSupport } from "@/hooks/useDashboard";
import { reasonTextNb, weekObjectiveLabel, workoutTypeLabel } from "./cockpitUtils";

const ROLE: Record<string, string> = {
  decisive: "Utslagsgivende",
  supporting: "Støttende",
  missing: "Mangler",
};

const INELIGIBLE: Record<string, string> = {
  rest_required: "hvile er påkrevd",
  recovery_required: "restitusjon er påkrevd",
  hard_session_guardrail: "hard økt er sperret",
  already_trained_today: "trening er allerede gjennomført i dag",
  high_hard_session_density: "for mange harde økter",
  recovery_phase: "restitusjonsfase",
  rest_not_indicated: "hvile er ikke indikert",
};

export function WhyThisWorkout({
  explanation,
  fallbackReasons,
  workoutType,
  asOfDate,
  data,
}: {
  explanation?: DecisionExplanation;
  fallbackReasons?: DecisionReason[];
  workoutType?: string;
  asOfDate?: string;
  data?: TodayDashboardPayload;
}) {
  const historical = useDecisionHistoricalSupport(workoutType, asOfDate, Boolean(workoutType));
  const advice = explanation?.advice;
  const signals = data?.recommendation?.signals || [];
  const candidates = (data as TodayDashboardPayload & { candidate_workouts?: Array<{ workout_type?: string; eligible?: boolean; ineligible_reason?: string }> })?.candidate_workouts;
  const plannedToday = data?.weekly_plan?.sessions?.find((session) => (
    session.date === asOfDate
  ))?.type;

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
      <h2 className="text-lg font-semibold text-slate-900">Hele vurderingen</h2>
      <div className="mt-3 space-y-4 text-sm text-slate-700">
        {advice ? (
          <>
            <SignalList title="Taler for" items={advice.supporting} />
            <SignalList title="Taler imot" items={advice.cautions} />
            <SignalList title="Usikkerhet" items={advice.limitations} />
            <p>Manglende data betyr ikke at du trenger hvile.</p>
          </>
        ) : (
          <SignalList title="Begrunnelse" items={(fallbackReasons || []).map(reasonTextNb)} />
        )}

        {signals.length ? (
          <div>
            <h3 className="font-semibold text-slate-900">Signaler</h3>
            <ul className="mt-1 space-y-2">
              {signals.map((signal) => (
                <li key={signal.factor} className="rounded-lg bg-slate-50 px-3 py-2">
                  <p className="font-medium text-slate-900">{signal.label}</p>
                  <p>
                    {signal.value == null ? "Ukjent" : `${signal.value}${signal.unit ? ` ${signal.unit}` : ""}`}
                    {signal.source ? ` · ${signal.source}` : ""}
                    {signal.role ? ` · ${ROLE[signal.role] || signal.role}` : ""}
                  </p>
                  {signal.note ? <p className="text-xs text-slate-500">{signal.note}</p> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {data?.weekly_plan?.week_objective ? (
          <p>Ukeplanen: {weekObjectiveLabel(data.weekly_plan.week_objective)}</p>
        ) : null}
        {plannedToday && plannedToday !== workoutType ? (
          <p>
            Ukeplanen foreslo {workoutTypeLabel(plannedToday)} i dag.
            Dagens vurdering valgte {workoutType ? workoutTypeLabel(workoutType) : "et annet råd"} fordi de målte begrensningene gjelder foran planen.
          </p>
        ) : plannedToday ? (
          <p>Dagens råd følger ukeplanens økt: {workoutTypeLabel(plannedToday)}.</p>
        ) : null}
        {data?.goal?.target_event ? <p>Mål: {String(data.goal.target_event)}</p> : null}

        {candidates?.length ? (
          <div>
            <h3 className="font-semibold text-slate-900">Andre økter</h3>
            <ul className="mt-1 list-disc pl-4">
              {candidates.filter((item) => item.workout_type !== workoutType).map((item) => (
                <li key={item.workout_type}>
                  {workoutTypeLabel(item.workout_type)}
                  {item.eligible === false ? ` ble ikke valgt${item.ineligible_reason ? `: ${INELIGIBLE[item.ineligible_reason] || item.ineligible_reason}` : ""}.` : " var mulig, men ikke førstevalget."}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {historical.data?.disclaimer ? (
          <p className="text-xs text-slate-500">{historical.data.disclaimer}</p>
        ) : null}
        <p className="text-xs text-slate-500">
          Sikkerheten i øktvalget er skilt fra hvor komplett datagrunnlaget er.
        </p>
      </div>
    </section>
  );
}

function SignalList({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <div>
      <h3 className="font-semibold text-slate-900">{title}</h3>
      <ul className="list-disc space-y-1 pl-4">
        {items.map((text) => <li key={text}>{text}</li>)}
      </ul>
    </div>
  );
}
