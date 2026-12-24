"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { formatDistance } from "@/components/segments/segmentFormat";

export default function SegmentValidationPage() {
  const query = useQuery({
    queryKey: ["segment-validation"],
    queryFn: async () => {
      const response = await fetch("/api/segments/validation");
      if (!response.ok) throw new Error("validation");
      return response.json() as Promise<{
        segmentCount: number;
        effortCount: number;
        uncertainCount: number;
        segments: Array<{ segmentId: string; name: string; distanceM: number; effortCount: number }>;
        uncertain: Array<{ effortId: string; activityId: string; flags?: string[] }>;
      }>;
    },
  });

  return (
    <main className="mx-auto max-w-5xl space-y-4 p-4 md:p-10">
      <h1 className="text-2xl font-semibold text-slate-900">Segmentvalidering</h1>
      <p className="text-sm text-slate-600">Lokal kontroll av geometri, passeringer og usikre treff. Presisjon rapporteres ikke uten merket fasit.</p>
      {query.isLoading ? <p role="status">Henter validering…</p> : null}
      {query.data ? (
        <>
          <p className="text-sm">{query.data.segmentCount} segmenter, {query.data.effortCount} passeringer, {query.data.uncertainCount} usikre.</p>
          <ul className="space-y-1 text-sm">
            {query.data.segments.map((segment) => (
              <li key={segment.segmentId}>
                <Link href={`/segmenter/${segment.segmentId}`} className="underline">{segment.name}</Link>
                {" · "}
                {formatDistance(segment.distanceM)}
                {" · "}
                {segment.effortCount} passeringer
              </li>
            ))}
          </ul>
          <h2 className="text-lg font-semibold">Usikre passeringer</h2>
          <ul className="space-y-1 text-sm">
            {query.data.uncertain.map((effort) => (
              <li key={effort.effortId}>{effort.activityId}: {(effort.flags || []).join(", ") || "usikker"}</li>
            ))}
          </ul>
        </>
      ) : null}
    </main>
  );
}
