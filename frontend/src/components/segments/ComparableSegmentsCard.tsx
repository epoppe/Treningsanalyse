"use client";

import Link from "next/link";
import { useState } from "react";
import { useComparableSegments, type ComparableSegmentRow } from "@/hooks/useActivitySegments";
import { formatDateNb } from "@/utils/displayFormat";
import { formatDistance, formatDuration, formatPace } from "./segmentFormat";

const VISIBLE_PASSAGES = 8;

function SegmentPassages({ segment }: { segment: ComparableSegmentRow }) {
  const [showAll, setShowAll] = useState(false);
  const passages = showAll ? segment.passages : segment.passages.slice(0, VISIBLE_PASSAGES);
  const hiddenCount = segment.passages.length - passages.length;

  return (
    <li className="rounded-lg border border-slate-200 px-3 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <p className="text-sm font-medium text-slate-900">{segment.name}</p>
          <p className="text-xs text-slate-600">
            Nøyaktig {formatDistance(segment.distanceM)}
            {" · "}
            denne økten {formatDuration(segment.currentEqualLengthSeconds)}
            {" · "}
            {segment.passageCount} like passeringer
          </p>
        </div>
        <Link href={`/segmenter/${segment.segmentId}`} className="inline-flex min-h-11 items-center text-sm underline">
          Åpne segment
        </Link>
      </div>
      <ol className="mt-2 space-y-1 text-sm text-slate-700">
        {passages.map((passage, index) => (
          <li key={passage.effortId} className={passage.current ? "font-medium text-slate-900" : undefined}>
            <span className="tabular-nums">{index + 1}.</span>
            {" "}
            {passage.date ? formatDateNb(passage.date) : "Ukjent dato"}
            {" · "}
            {passage.current ? "Denne økten" : (passage.activityName || "Annen økt")}
            {passage.passageNumber > 1 ? ` · passering ${passage.passageNumber}` : ""}
            {" · "}
            {formatDuration(passage.equalLengthSeconds)}
            {" · "}
            {formatPace(passage.pace)}
            {" · "}
            {formatDistance(passage.distanceM)}
            {!passage.current ? (
              <>
                {" · "}
                <Link href={`/activities/${passage.activityId}`} className="underline">Se</Link>
              </>
            ) : null}
          </li>
        ))}
      </ol>
      {hiddenCount > 0 ? (
        <button
          type="button"
          className="mt-2 min-h-11 text-sm underline"
          onClick={() => setShowAll(true)}
        >
          Vis {hiddenCount} flere
        </button>
      ) : null}
    </li>
  );
}

export function ComparableSegmentsCard({ activityId }: { activityId: string }) {
  const query = useComparableSegments(activityId);

  if (query.isLoading) {
    return <p className="text-sm text-slate-600" role="status">Henter like segmenter…</p>;
  }
  if (query.isError) {
    return <p className="text-sm text-rose-700" role="alert">Kunne ikke hente like segmenter.</p>;
  }
  const payload = query.data;
  if (!payload) return null;

  if (payload.status === "missing_gps") {
    return (
      <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Eksakt like segmenter</h2>
        <p className="mt-2 text-sm text-slate-700">Denne aktiviteten mangler GPS-data for segmentsammenligning.</p>
      </section>
    );
  }

  if (payload.status === "not_indexed") {
    return (
      <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Eksakt like segmenter</h2>
        <p className="mt-2 text-sm text-slate-700">Segmentene for denne økten er ikke indeksert ennå.</p>
      </section>
    );
  }

  if (payload.status === "computing") {
    return (
      <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Eksakt like segmenter</h2>
        <p className="mt-2 text-sm text-slate-700" role="status">Beregner passeringer med nøyaktig samme lengde…</p>
      </section>
    );
  }

  if (payload.status !== "ok") return null;

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
      <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Øktsegmenter</p>
      <h2 className="mt-1 text-lg font-semibold text-slate-900">Eksakt like segmenter</h2>
      <p className="mt-1 text-sm text-slate-600">
        Listen viser bare passeringer av samme strekning med nøyaktig samme lengde. Rangeringen går fra raskeste til tregeste tid.
      </p>
      {payload.segments.length === 0 ? (
        <p className="mt-3 text-sm text-slate-700">Ingen andre økter har passert de samme segmentene med nøyaktig samme lengde.</p>
      ) : (
        <ul className="mt-3 space-y-3">
          {payload.segments.map((segment) => (
            <SegmentPassages key={segment.segmentId} segment={segment} />
          ))}
        </ul>
      )}
    </section>
  );
}
