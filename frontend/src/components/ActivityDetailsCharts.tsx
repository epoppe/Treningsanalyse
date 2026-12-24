"use client";

import dynamic from "next/dynamic";
import type { AsyncLoadState } from "@/utils/metricState";
import { ChartShell } from "@/components/charts/ChartShell";

const PlotlyChart = dynamic(() => import("@/components/PlotlyChart"), {
  ssr: false,
  loading: () => (
    <p className="flex h-full items-center justify-center text-sm text-slate-500">
      Laster graf...
    </p>
  ),
});

interface ActivityDetailsChartsProps {
  detailsState: AsyncLoadState;
  detailsData: Record<string, unknown>[];
  highlight?: { start: string; end: string } | null;
}

function elapsedHighlight(
  detailsData: Record<string, unknown>[],
  highlight?: { start: string; end: string } | null,
): { start: string; end: string } | null {
  if (!highlight) return null;
  const pick = (stamp: string) => {
    const row = detailsData.find((item) => String(item.timestamp) >= stamp) || detailsData[detailsData.length - 1];
    const elapsed = row?.elapsed_time;
    return elapsed == null ? null : String(elapsed);
  };
  const start = pick(highlight.start);
  const end = pick(highlight.end);
  if (!start || !end) return null;
  return { start, end };
}

const ActivityDetailsCharts = ({
  detailsState,
  detailsData,
  highlight,
}: ActivityDetailsChartsProps) => {
  const speedUsesElapsed = detailsData.some((row) => row.elapsed_time != null);
  const speedHighlight = speedUsesElapsed ? elapsedHighlight(detailsData, highlight) : highlight;
  if (detailsState === "missing") {
    return (
      <ChartShell title="Øktdetaljer" isEmpty emptyMessage="Ingen tidsseriedata (FIT-detaljer) tilgjengelig for denne aktiviteten." />
    );
  }

  if (detailsState !== "ready") {
    return null;
  }

  return (
    <div className="mt-4 space-y-4">
      <ChartShell title="Puls over tid" heightClassName="h-96">
        <PlotlyChart
          data={detailsData}
          xKey="timestamp"
          yKeys={["heart_rate"]}
          title="Puls over tid"
          yAxisTitle="Puls (bpm)"
          highlight={highlight}
        />
      </ChartShell>

      <ChartShell title="Fart over tid" heightClassName="h-96">
        <PlotlyChart
          data={detailsData}
          xKey={speedUsesElapsed ? "elapsed_time" : "timestamp"}
          yKeys={["speed"]}
          title="Fart over tid"
          xAxisTitle="Tid (sek)"
          yAxisTitle="Fart (km/t)"
          highlight={speedHighlight}
        />
      </ChartShell>

      <ChartShell title="Høydeprofil" heightClassName="h-96">
        <PlotlyChart
          data={detailsData}
          xKey="timestamp"
          yKeys={["altitude"]}
          title="Høydeprofil"
          yAxisTitle="Høydemeter (moh)"
          highlight={highlight}
        />
      </ChartShell>
    </div>
  );
};

export default ActivityDetailsCharts;
