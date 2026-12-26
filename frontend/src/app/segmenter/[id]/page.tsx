"use client";

import { useParams } from "next/navigation";
import { useMemo, useState } from "react";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { SegmentComparison } from "@/components/segments/SegmentComparison";
import { SegmentElevationProfile } from "@/components/segments/SegmentElevationProfile";
import { SegmentMap } from "@/components/segments/SegmentMap";
import { SegmentQualityBadge } from "@/components/segments/SegmentQualityBadge";
import { formatDistance, formatDuration, formatGrade, formatPace } from "@/components/segments/segmentFormat";
import { useSegmentActions, useSegmentDetail, useSegmentEfforts, useSegmentGeometry } from "@/hooks/useSegmentLibrary";

export default function SegmentDetailPage() {
  const params = useParams();
  const segmentId = String(params.id || "");
  const detail = useSegmentDetail(segmentId);
  const efforts = useSegmentEfforts(segmentId);
  const geometry = useSegmentGeometry(segmentId);
  const { patch } = useSegmentActions(segmentId);
  const [name, setName] = useState("");
  const rankedEfforts = useMemo(() => {
    const rows = [...(efforts.data?.efforts || [])];
    rows.sort((left, right) => {
      const leftComparable = left.equalLengthSeconds != null;
      const rightComparable = right.equalLengthSeconds != null;
      if (leftComparable !== rightComparable) return leftComparable ? -1 : 1;
      const leftTime = leftComparable ? left.equalLengthSeconds : left.elapsedSeconds;
      const rightTime = rightComparable ? right.equalLengthSeconds : right.elapsedSeconds;
      if (leftTime == null && rightTime == null) return 0;
      if (leftTime == null) return 1;
      if (rightTime == null) return -1;
      if (leftTime !== rightTime) return leftTime - rightTime;
      return String(right.startTimestamp || "").localeCompare(String(left.startTimestamp || ""));
    });
    return rows;
  }, [efforts.data?.efforts]);

  if (detail.isLoading) return <p className="p-6" role="status">Henter segment…</p>;
  if (detail.isError || !detail.data) return <p className="p-6" role="alert">Segmentet ble ikke funnet.</p>;
  const data = detail.data;
  const profile = Array.isArray(data.elevationProfile)
    ? (data.elevationProfile as Array<{ altitudeM?: number | null }>).map((item) => item.altitudeM)
    : [];

  return (
    <main className="mx-auto max-w-6xl space-y-4 p-4 md:p-10">
      <header>
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Segment</p>
        <h1 className="text-2xl font-semibold text-slate-900">{String(data.name)}</h1>
        <p className="mt-1 text-sm text-slate-600">
          {formatDistance(Number(data.distanceM))} · {formatGrade(data.averageGrade as number | null)} · {String(data.effortCount || 0)} passeringer
          {" · "}
          {data.firstEffortAt ? String(data.firstEffortAt).slice(0, 10) : "–"}
          {" – "}
          {data.lastEffortAt ? String(data.lastEffortAt).slice(0, 10) : "–"}
        </p>
      </header>
      <div className="grid gap-4 md:grid-cols-2">
        <SegmentMap points={geometry.data?.points || []} />
        <SegmentElevationProfile altitudes={profile} />
      </div>
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-4 text-sm">
        <div><dt className="text-slate-500">Beste observerte tid <InfoTooltip metric="segment_best_time" /></dt><dd>{formatDuration(data.bestElapsedSeconds as number | null)}</dd></div>
        <div><dt className="text-slate-500">Median tid</dt><dd>{formatDuration(data.medianElapsedSeconds as number | null)}</dd></div>
        <div><dt className="text-slate-500">Gjennomsnittstid</dt><dd>{formatDuration(data.averageElapsedSeconds as number | null)}</dd></div>
        <div><dt className="text-slate-500">Siste tid</dt><dd>{formatDuration(data.lastElapsedSeconds as number | null)}</dd></div>
        <div><dt className="text-slate-500">Gjennomsnittspuls</dt><dd>{data.averageHr == null ? "–" : Math.round(Number(data.averageHr))}</dd></div>
        <div><dt className="text-slate-500">Godkjente passeringer</dt><dd>{String(data.approvedEffortCount ?? data.statistics && (data.statistics as { approvedEffortCount?: number }).approvedEffortCount ?? "–")}</dd></div>
        <div><dt className="text-slate-500">Høydegevinst</dt><dd>{data.elevationGainM == null ? "–" : `${Math.round(Number(data.elevationGainM))} m`}</dd></div>
        <div><dt className="text-slate-500">Stigning</dt><dd>{formatGrade(data.averageGrade as number | null)}</dd></div>
      </dl>
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (name.trim()) patch.mutate({ name: name.trim() });
        }}
      >
        <input className="rounded border border-slate-300 px-2 py-1 text-sm" placeholder="Eget navn" value={name} onChange={(event) => setName(event.target.value)} />
        <button type="submit" className="rounded-md border border-slate-300 px-3 py-1 text-sm">Lagre navn</button>
        <button type="button" className="rounded-md border border-slate-300 px-3 py-1 text-sm" onClick={() => patch.mutate({ favorite: !data.favorite })}>
          {data.favorite ? "Fjern favoritt" : "Merk som favoritt"}
        </button>
        <button type="button" className="rounded-md border border-slate-300 px-3 py-1 text-sm" onClick={() => patch.mutate({ hidden: true })}>Skjul segment</button>
      </form>
      <div className="overflow-x-auto">
        <table className="min-w-full text-left text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-slate-600">
              <th className="py-2 pr-3">Plass</th>
              <th className="py-2 pr-3">Dato</th>
              <th className="py-2 pr-3">Aktivitet</th>
              <th className="py-2 pr-3">Lengde</th>
              <th className="py-2 pr-3">Tid</th>
              <th className="py-2 pr-3">Tempo</th>
              <th className="py-2 pr-3">Puls</th>
              <th className="py-2 pr-3">Kadens</th>
              <th className="py-2 pr-3">Effekt</th>
              <th className="py-2 pr-3">Temperatur</th>
              <th className="py-2 pr-3">Justert puls</th>
              <th className="py-2 pr-3">Distanse før <InfoTooltip metric="segment_distance_before" /></th>
              <th className="py-2 pr-3">Passering</th>
              <th className="py-2">Kvalitet</th>
            </tr>
          </thead>
          <tbody>
            {rankedEfforts.map((effort, index) => (
              <tr key={effort.effortId} className="border-b border-slate-100">
                <td className="py-2 pr-3">{effort.equalLengthSeconds == null ? "–" : index + 1}</td>
                <td className="py-2 pr-3">{effort.startTimestamp ? effort.startTimestamp.slice(0, 10) : "–"}</td>
                <td className="py-2 pr-3">
                  {effort.activityId}
                  {" "}
                  <a className="underline" href={`/avspilling/${effort.activityId}?start=${effort.distanceBeforeM ?? 0}&end=${(effort.distanceBeforeM ?? 0) + Number(data.distanceM || 0)}&segment=${encodeURIComponent(String(data.name))}`}>Spill av</a>
                </td>
                <td className="py-2 pr-3">{effort.equalLengthSeconds == null ? formatDistance(effort.actualDistanceM) : formatDistance(Number(data.distanceM))}</td>
                <td className="py-2 pr-3">{formatDuration(effort.equalLengthSeconds ?? effort.elapsedSeconds)}</td>
                <td className="py-2 pr-3">{formatPace(effort.equalLengthSeconds != null && Number(data.distanceM) > 0 ? effort.equalLengthSeconds / (Number(data.distanceM) / 1000) : effort.pace)}</td>
                <td className="py-2 pr-3">{effort.averageHr == null ? "–" : Math.round(effort.averageHr)}</td>
                <td className="py-2 pr-3">{effort.cadence == null ? "–" : Math.round(effort.cadence)}</td>
                <td className="py-2 pr-3">{effort.power == null ? "–" : `${Math.round(effort.power)} W`}</td>
                <td className="py-2 pr-3">{effort.temperature == null ? "–" : `${Math.round(effort.temperature)} °C`}</td>
                <td className="py-2 pr-3">Ikke validert</td>
                <td className="py-2 pr-3">{formatDistance(effort.distanceBeforeM)}</td>
                <td className="py-2 pr-3">{effort.passageNumber}</td>
                <td className="py-2">
                  <SegmentQualityBadge quality={effort.quality} />
                  <button
                    type="button"
                    className="ml-2 text-xs underline"
                    onClick={() => void fetch(`/api/segments/efforts/${effort.effortId}/reject`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).then(() => efforts.refetch())}
                  >
                    Rapporter feil
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <SegmentComparison efforts={rankedEfforts} distanceM={Number(data.distanceM)} />
    </main>
  );
}
