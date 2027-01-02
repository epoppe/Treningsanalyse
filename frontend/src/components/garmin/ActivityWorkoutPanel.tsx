"use client";

import { useEffect, useState } from "react";
import { api } from "@/utils/api";

type WorkoutPayload = {
  status?: string;
  workouts?: Array<{
    workout_name?: string | null;
    sport?: string | null;
    steps?: Array<{ step_index?: number; intensity?: string; duration_type?: string; duration_value?: number | null }>;
  }>;
};

export function ActivityWorkoutPanel({ activityId }: { activityId: string }) {
  const [payload, setPayload] = useState<WorkoutPayload | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.getGarminPersonalWorkouts(activityId).then((data) => {
      if (!cancelled) setPayload(data as WorkoutPayload);
    }).catch(() => {
      if (!cancelled) setPayload({ status: "read_error", workouts: [] });
    });
    return () => {
      cancelled = true;
    };
  }, [activityId]);

  if (!payload || payload.status === "not_synced") {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-3 text-sm text-slate-600">
        Ingen lagret treningsøkt fra Personal API for denne aktiviteten. Gjennomførte runder vises fortsatt fra aktivitetsdata.
      </section>
    );
  }
  if (payload.status === "garmin_reported_none" || !(payload.workouts || []).length) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-3 text-sm text-slate-600">
        Garmin rapporterte ingen koblet treningsøkt. Planen er ikke rekonstruert fra gjennomføringen.
      </section>
    );
  }
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-3 space-y-2 text-sm">
      <h2 className="text-sm font-semibold text-slate-900">Treningsøkt knyttet til aktiviteten</h2>
      {(payload.workouts || []).map((workout, index) => (
        <div key={`${workout.workout_name}-${index}`}>
          <p>{workout.workout_name || "Uten navn"}{workout.sport ? ` · ${workout.sport}` : ""}</p>
          <ol className="list-decimal pl-5 text-slate-700">
            {(workout.steps || []).map((step) => (
              <li key={step.step_index}>
                {step.intensity || "steg"} · {step.duration_type || "ukjent varighet"} {step.duration_value ?? ""}
              </li>
            ))}
          </ol>
        </div>
      ))}
      <p className="text-slate-600">
        Stegene kommer fra workout-endepunktet og har mål og sluttvilkår. De er ikke gjennomførte runder og er ikke rekonstruert fra FIT.
        Swagger beskriver navnet som økten som ble utført. Om stegene er den opprinnelige planen, er ikke live-verifisert.
      </p>
    </section>
  );
}
