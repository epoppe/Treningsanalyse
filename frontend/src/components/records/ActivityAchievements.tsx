"use client";

import Link from "next/link";
import { useActivityAchievements } from "@/hooks/useRecords";

export function ActivityAchievements({ activityId }: { activityId: string }) {
  const query = useActivityAchievements(activityId);
  if (query.isLoading) return <p className="text-sm text-slate-600">Henter prestasjoner…</p>;
  if (query.isError) return <p className="text-sm text-rose-700">Kunne ikke hente prestasjoner.</p>;
  const achievements = query.data?.achievements || [];
  const candidates = query.data?.candidates || [];
  return (
    <section className="rounded-lg border border-slate-200 p-3">
      <h2 className="text-sm font-semibold text-slate-900">Prestasjoner på denne løpeturen</h2>
      {achievements.length === 0 ? (
        <p className="mt-2 text-sm text-slate-600">Ingen registrerte rekordhendelser for denne økten ennå.</p>
      ) : (
        <ul className="mt-2 space-y-1 text-sm">
          {achievements.map((item: any) => (
            <li key={`${item.candidate_id}-${item.event_type}`}>
              {item.title}
              {item.detail ? ` · ${item.detail}` : ""}
              <span className="text-slate-500">
                {item.still_current ? " · Fortsatt gjeldende" : " · Rekord på gjennomføringstidspunktet"}
              </span>
            </li>
          ))}
        </ul>
      )}
      {candidates.length ? (
        <ul className="mt-2 space-y-1 text-xs text-slate-600">
          {candidates.filter((row: any) => row.quality_status === "AUTO_ACCEPTED" || row.quality_status === "VERIFIED").slice(0, 8).map((row: any) => (
            <li key={row.candidate_id}>
              {row.name}: {row.start_distance_m == null ? "intervall ukjent" : `${Math.round(row.start_distance_m)}–${Math.round(row.end_distance_m)} m`}
              {" · "}
              {row.start_distance_m != null && row.end_distance_m != null && row.end_distance_m > row.start_distance_m ? (
                <Link href={`/avspilling/${activityId}?start=${row.start_distance_m}&end=${row.end_distance_m}`} className="underline">Marker intervall</Link>
              ) : (
                <Link href={`/avspilling/${activityId}`} className="underline">Spill av</Link>
              )}
            </li>
          ))}
        </ul>
      ) : null}
      <p className="mt-2 text-xs text-slate-500">
        Distanserekorder på økten kan åpnes i{" "}
        <Link href="/analyse/form?visning=rekorder" className="underline">Mine rekorder</Link>.
      </p>
    </section>
  );
}
