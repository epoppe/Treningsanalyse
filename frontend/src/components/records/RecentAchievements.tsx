"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRecentAchievements } from "@/hooks/useRecords";
import { ChangeExplanation, type ChangeExplanationPayload } from "@/components/changes/ChangeExplanation";
import { api } from "@/utils/api";

export function RecentAchievements() {
  const query = useRecentAchievements();
  const rows = (query.data?.rows || []).slice(0, 4);
  const [recordChange, setRecordChange] = useState<ChangeExplanationPayload | null>(null);
  useEffect(() => {
    api.getRecentChanges({ result_type: "record" }).then((payload) => {
      setRecordChange((payload.rows || [])[0] || null);
    }).catch(() => setRecordChange(null));
  }, []);
  if (!rows.length && !recordChange) return null;
  return (
    <section className="rounded-lg border border-slate-200 p-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-900">Nye prestasjoner</h2>
        <Link href="/analyse/form?visning=rekorder" className="text-xs underline">Vis alle prestasjoner</Link>
      </div>
      <ul className="mt-2 space-y-1 text-sm">
        {rows.map((row: any) => (
          <li key={`${row.activity_id}-${row.title}`}>
            <Link href={`/activities/${row.activity_id}`} className="underline">{row.title}</Link>
            <span className="text-slate-500"> · {row.date}</span>
          </li>
        ))}
      </ul>
      <ChangeExplanation change={recordChange} />
    </section>
  );
}
