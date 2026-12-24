"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { useActivitySegments } from "@/hooks/useActivitySegments";
import { SegmentMap } from "./SegmentMap";
import { SegmentQualityBadge } from "./SegmentQualityBadge";
import { formatDistance, formatDuration, formatGrade, formatPace } from "./segmentFormat";

const STANDARD = [200, 400, 600, 800, 1000, 1500, 2000, 3000, 5000, 10000];

interface PreviewPayload {
  distanceM: number;
  points: number[][];
  elevationProfile: Array<number | null>;
  classification?: { averageGrade?: number | null; topography?: string | null };
  estimatedHistoricalHits?: number | null;
}

export function ActivitySegmentsCard({
  activityId,
  onHover,
}: {
  activityId: string;
  onHover?: (range: { start: string; end: string } | null) => void;
}) {
  const { query, discover } = useActivitySegments(activityId);
  const [openId, setOpenId] = useState<string | null>(null);
  const [hoverId, setHoverId] = useState<string | null>(null);
  const [track, setTrack] = useState<number[][]>([]);
  const [segmentPoints, setSegmentPoints] = useState<number[][]>([]);
  const [mode, setMode] = useState<"distance" | "range">("distance");
  const [startM, setStartM] = useState("0");
  const [endM, setEndM] = useState("600");
  const [distanceM, setDistanceM] = useState("600");
  const [name, setName] = useState("");
  const [favorite, setFavorite] = useState(false);
  const [preview, setPreview] = useState<PreviewPayload | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void fetch(`/api/activities/${activityId}/route-geometry`)
      .then((response) => (response.ok ? response.json() : null))
      .then((payload: { points?: number[][] } | null) => {
        if (!cancelled) setTrack(payload?.points || []);
      })
      .catch(() => {
        if (!cancelled) setTrack([]);
      });
    return () => {
      cancelled = true;
    };
  }, [activityId]);

  useEffect(() => {
    if (!hoverId) {
      setSegmentPoints([]);
      return undefined;
    }
    let cancelled = false;
    void fetch(`/api/segments/${hoverId}/geometry`)
      .then((response) => (response.ok ? response.json() : null))
      .then((payload: { points?: number[][] } | null) => {
        if (!cancelled) setSegmentPoints(payload?.points || []);
      })
      .catch(() => {
        if (!cancelled) setSegmentPoints([]);
      });
    return () => {
      cancelled = true;
    };
  }, [hoverId]);

  if (query.isLoading) return <p className="text-sm text-slate-600" role="status">Henter segmenter…</p>;
  if (query.isError) return <p className="text-sm text-rose-700" role="alert">Kunne ikke hente segmenter.</p>;
  const payload = query.data;
  if (!payload) return null;

  if (payload.status === "missing_gps") {
    return <p className="text-sm text-slate-700">Denne aktiviteten mangler GPS-data for segmenter.</p>;
  }

  const createBody = () => ({
    activityId,
    startDistanceM: Number(startM),
    distanceM: mode === "distance" ? Number(distanceM) : undefined,
    endDistanceM: mode === "range" ? Number(endM) : undefined,
    name: name || undefined,
    favorite,
    searchHistory: true,
  });

  const previewSegment = async () => {
    setMessage(null);
    const response = await fetch("/api/segments/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(createBody()),
    });
    if (!response.ok) {
      setPreview(null);
      setMessage("Kunne ikke forhåndsvise segmentet.");
      return;
    }
    setPreview(await response.json());
  };

  const createSegment = async () => {
    setMessage(null);
    setSaving(true);
    try {
      const response = await fetch("/api/segments", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(createBody()),
      });
      if (!response.ok) {
        setMessage("Kunne ikke opprette segmentet.");
        return;
      }
      setMessage("Segmentet er lagret, og historiske passeringer er søkt opp.");
      void query.refetch();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-slate-700">
          {payload.segmentCount || 0} identifiserte segmenter
          <InfoTooltip metric="gps_segment" />
          {" · "}
          {payload.highQualityCount || 0} med høy datakvalitet
          {" · "}
          {payload.limitedQualityCount || 0} med begrenset datakvalitet
        </p>
        <div className="flex gap-2">
          <Link href="/segmenter" className="text-sm underline">Mine segmenter</Link>
          {payload.status === "not_indexed" ? (
            <button type="button" className="rounded-md border border-slate-300 px-3 py-1 text-sm" onClick={() => discover.mutate()}>
              Finn segmenter
            </button>
          ) : null}
        </div>
      </div>

      {payload.segments.length === 0 ? (
        <p className="text-sm text-slate-600">Ingen segmentpasseringer er registrert for denne løpeturen ennå.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-slate-600">
                <th className="py-2 pr-3">Segment</th>
                <th className="py-2 pr-3">Lengde</th>
                <th className="py-2 pr-3">Stigning</th>
                <th className="py-2 pr-3">Passeringstid</th>
                <th className="py-2 pr-3">Tempo</th>
                <th className="py-2 pr-3">Puls</th>
                <th className="py-2 pr-3">Historiske passeringer</th>
                <th className="py-2">Kvalitet</th>
              </tr>
            </thead>
            <tbody>
              {payload.segments.map((segment) => (
                <tr
                  key={segment.segmentId}
                  className="border-b border-slate-100"
                  onMouseEnter={() => {
                    setHoverId(segment.segmentId);
                    if (segment.startTimestamp && segment.endTimestamp) {
                      onHover?.({ start: segment.startTimestamp, end: segment.endTimestamp });
                    }
                  }}
                  onMouseLeave={() => {
                    setHoverId(null);
                    onHover?.(null);
                  }}
                >
                  <td className="py-2 pr-3">
                    <button type="button" className="text-left underline" onClick={() => setOpenId(openId === segment.segmentId ? null : segment.segmentId)}>
                      {segment.name}
                    </button>
                    {segment.passageCount > 1 ? <span className="ml-2 text-slate-500">{segment.passageCount} passeringer</span> : null}
                    {openId === segment.segmentId ? (
                      <ol className="mt-1 list-decimal pl-5 text-slate-700">
                        {segment.efforts.map((effort) => (
                          <li key={effort.effortId}>{formatDuration(effort.elapsedSeconds)}</li>
                        ))}
                      </ol>
                    ) : null}
                    <div>
                      <Link href={`/segmenter/${segment.segmentId}`} className="text-xs underline">Åpne segment</Link>
                    </div>
                  </td>
                  <td className="py-2 pr-3">{formatDistance(segment.distanceM)}</td>
                  <td className="py-2 pr-3">{formatGrade(segment.averageGrade)}</td>
                  <td className="py-2 pr-3">{formatDuration(segment.elapsedSeconds)}</td>
                  <td className="py-2 pr-3">{formatPace(segment.pace)}</td>
                  <td className="py-2 pr-3">{segment.averageHr == null ? "–" : Math.round(segment.averageHr)}</td>
                  <td className="py-2 pr-3">{segment.historicalPassages ?? "–"}</td>
                  <td className="py-2"><SegmentQualityBadge quality={segment.quality} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {track.length > 1 ? (
        <div>
          <p className="mb-1 text-sm text-slate-700">Segmenter på løperuten</p>
          <SegmentMap points={segmentPoints} track={track} highlight={Boolean(hoverId)} />
        </div>
      ) : null}

      <form
        className="grid gap-2 rounded-lg border border-slate-200 p-3 md:grid-cols-4"
        onSubmit={(event) => {
          event.preventDefault();
          void createSegment();
        }}
      >
        <p className="md:col-span-4 text-sm font-medium text-slate-900">Opprett segment</p>
        <div className="md:col-span-4 flex flex-wrap gap-2">
          <button type="button" className={`rounded-md border px-3 py-1 text-sm ${mode === "range" ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300"}`} onClick={() => setMode("range")}>
            Start og slutt
          </button>
          <button type="button" className={`rounded-md border px-3 py-1 text-sm ${mode === "distance" ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300"}`} onClick={() => setMode("distance")}>
            Start og standarddistanse
          </button>
        </div>
        <label className="text-sm">
          Start (meter)
          <input className="mt-1 w-full rounded border border-slate-300 px-2 py-1" value={startM} onChange={(event) => setStartM(event.target.value)} />
        </label>
        {mode === "distance" ? (
          <label className="text-sm">
            Standarddistanse
            <select className="mt-1 w-full rounded border border-slate-300 px-2 py-1" value={distanceM} onChange={(event) => setDistanceM(event.target.value)}>
              {STANDARD.map((value) => (
                <option key={value} value={value}>{value} m</option>
              ))}
            </select>
          </label>
        ) : (
          <label className="text-sm">
            Slutt (meter)
            <input className="mt-1 w-full rounded border border-slate-300 px-2 py-1" value={endM} onChange={(event) => setEndM(event.target.value)} />
          </label>
        )}
        <label className="text-sm">
          Navn
          <input className="mt-1 w-full rounded border border-slate-300 px-2 py-1" value={name} onChange={(event) => setName(event.target.value)} />
        </label>
        <label className="flex items-center gap-2 self-end text-sm">
          <input type="checkbox" checked={favorite} onChange={(event) => setFavorite(event.target.checked)} />
          Favoritt
        </label>
        <button type="button" className="self-end rounded-md border border-slate-300 px-3 py-2 text-sm" onClick={() => void previewSegment()}>
          Forhåndsvis
        </button>
        <button type="submit" className="self-end rounded-md bg-slate-900 px-3 py-2 text-sm text-white" disabled={saving}>
          {saving ? "Lagrer…" : "Lagre segment"}
        </button>
        {preview ? (
          <div className="md:col-span-4 space-y-2 text-sm text-slate-700">
            <p>
              Forhåndsvisning: {formatDistance(preview.distanceM)}
              {" · "}
              {formatGrade(preview.classification?.averageGrade)}
              {" · "}
              {preview.estimatedHistoricalHits == null ? "historiske treff ukjent" : `${preview.estimatedHistoricalHits} historiske treff`}
            </p>
            <SegmentMap points={preview.points} track={track} highlight />
          </div>
        ) : null}
        {message ? <p className="md:col-span-4 text-sm text-slate-700">{message}</p> : null}
        <p className="md:col-span-4 text-xs text-slate-500">GPS-baserte standardsegmenter er omtrentlige og tilsvarer ikke sertifisert banemåling.</p>
      </form>
    </div>
  );
}
