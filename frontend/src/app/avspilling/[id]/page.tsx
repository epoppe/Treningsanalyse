"use client";

import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ActivityReplay } from "@/components/replay/ActivityReplay";

function ReplayPageInner() {
  const params = useParams();
  const search = useSearchParams();
  const activityId = String(params.id || "");
  const competitorIds = (search.get("with") || "").split(",").map((item) => item.trim()).filter(Boolean);
  const start = Number(search.get("start"));
  const end = Number(search.get("end"));
  const segment = Number.isFinite(start) && Number.isFinite(end) && end > start
    ? { startDistanceM: start, endDistanceM: end, name: search.get("segment") || "Segment" }
    : null;
  return (
    <main className="mx-auto min-w-0 max-w-6xl p-4 md:p-8">
      <ActivityReplay activityId={activityId} competitorIds={competitorIds} segment={segment} />
    </main>
  );
}

export default function ReplayPage() {
  return (
    <Suspense fallback={<p className="p-6 text-sm">Laster avspilling…</p>}>
      <ReplayPageInner />
    </Suspense>
  );
}
