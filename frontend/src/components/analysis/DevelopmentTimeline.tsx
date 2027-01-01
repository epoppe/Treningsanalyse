"use client";

import { memo, useEffect, useMemo, useRef, useState } from "react";
import {
  Brush,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
} from "recharts";
import type { TimeseriesPayload } from "@/types/analysis";
import { ANALYSIS_CHART_COLORS, CHART_LINE, CHART_MARGIN } from "@/components/charts/chartTheme";
import {
  ThemedCartesianGrid,
  ThemedLegend,
  ThemedTooltip,
  ThemedXAxis,
  ThemedYAxis,
} from "@/components/charts/ThemedRecharts";
import { formatRangeLabel } from "@/lib/analysisRange";
import {
  alignTimelineRows,
  autoTimelineYDomain,
  formatTimelineYTick,
  groupSeriesByUnit,
  insertGapNulls,
  seriesShowsGaps,
  timelineNumericValues,
  zoomTimelineYDomain,
  type TimelineRow,
  type TimelineSeriesMeta,
  type YDomain,
} from "@/lib/timelineSeries";
import {
  axisLabelProps,
  formatChartAxisDate,
  formatChartTooltipDate,
  formatWithUnit,
} from "@/lib/chartFormatters";
import { getAnalysisMetricLabel } from "@/lib/metrics";

const COLORS = [...ANALYSIS_CHART_COLORS];
const TIMELINE_SYNC_ID = "analyse-utvikling";
const TIMELINE_Y_AXIS_WIDTH = 72;
const TIMELINE_MARGIN = { ...CHART_MARGIN.compact, bottom: 8, left: 8 };

function formatHoverValue(
  value: string | number | null | undefined,
  unit: string,
): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "mangler";
  return unit ? formatWithUnit(value, unit, 1) : formatWithUnit(value, "", 1);
}

function HoverValueLabel({
  viewBox,
  lines,
}: {
  viewBox?: { x?: number; y?: number; height?: number };
  lines: Array<{ text: string; color: string }>;
}) {
  if (viewBox?.x == null || lines.length === 0) return null;
  const y = (viewBox.y ?? 0) + 12;
  const width = Math.max(...lines.map((line) => line.text.length)) * 6.3 + 8;
  const height = lines.length * 13 + 6;
  const gap = 10;
  const plotLeft = TIMELINE_MARGIN.left + TIMELINE_Y_AXIS_WIDTH;
  // Prefer left of the vertical line so the newest points on the right stay visible.
  const placeLeft = viewBox.x - gap - width >= plotLeft;
  const textX = placeLeft ? viewBox.x - gap : viewBox.x + gap;
  const rectX = placeLeft ? textX - width + 4 : textX - 4;
  return (
    <g>
      <rect
        x={rectX}
        y={y - 11}
        width={width}
        height={height}
        rx={3}
        fill="#ffffff"
        fillOpacity={0.92}
      />
      {lines.map((line, index) => (
        <text
          key={line.text}
          x={textX}
          y={y + index * 13}
          fill={line.color}
          fontSize={11}
          fontWeight={600}
          textAnchor={placeLeft ? "end" : "start"}
        >
          {line.text}
        </text>
      ))}
    </g>
  );
}

function YAxisWheelTarget({
  width,
  onZoom,
  onReset,
}: {
  width: number;
  onZoom: (deltaY: number, anchorRatio: number) => void;
  onReset: () => void;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const zoomRef = useRef(onZoom);
  zoomRef.current = onZoom;

  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const rect = el.getBoundingClientRect();
      const fromTop = rect.height > 0 ? (event.clientY - rect.top) / rect.height : 0.5;
      const anchorRatio = 1 - Math.min(1, Math.max(0, fromTop));
      zoomRef.current(event.deltaY, anchorRatio);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  return (
    <div
      ref={ref}
      className="absolute inset-y-0 left-0 z-10 cursor-ns-resize"
      style={{ width }}
      onDoubleClick={onReset}
      title="Rull for å zoome y-aksen. Dobbeltklikk for å nullstille."
      aria-label="Juster y-akse med musehjul"
    />
  );
}

function alignedSeries(
  payload: TimeseriesPayload,
  keys: string[],
): TimelineRow[] {
  const series: Record<string, Array<{ date: string; value: number | null }>> = {};
  keys.forEach((key) => {
    const meta = payload.series[key] as TimelineSeriesMeta | undefined;
    series[key] = insertGapNulls(payload.series[key]?.points || [], seriesShowsGaps(meta));
  });
  return alignTimelineRows(series);
}

export const DevelopmentTimeline = memo(function DevelopmentTimeline({
  data,
  selected,
  onToggleMetric,
  available,
  onSelectDate,
  rangeFrom,
  rangeTo,
  onRangeSelect,
  onClearRange,
}: {
  data?: TimeseriesPayload;
  selected: string[];
  onToggleMetric: (metric: string) => void;
  available: string[];
  onSelectDate?: (isoDate: string) => void;
  rangeFrom?: string;
  rangeTo?: string;
  onRangeSelect?: (from: string, to: string) => void;
  onClearRange?: () => void;
}) {
  const keys = data ? Object.keys(data.series) : selected;
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [hoverDate, setHoverDate] = useState<string | null>(null);
  const [yDomains, setYDomains] = useState<Record<string, YDomain>>({});

  const seriesMeta = useMemo(() => {
    const meta: Record<string, { label: string; unit: string; showGaps: boolean }> = {};
    keys.forEach((key) => {
      const s = data?.series[key];
      meta[key] = {
        label: getAnalysisMetricLabel(key, s),
        unit: s?.unit || s?.unit_note || "",
        showGaps: seriesShowsGaps(s),
      };
    });
    return meta;
  }, [data, keys]);

  useEffect(() => {
    setYDomains({});
  }, [data, keys.join("|")]);

  const unitGroups = useMemo(() => groupSeriesByUnit(keys, seriesMeta), [keys, seriesMeta]);
  const sharedRows = useMemo(() => {
    if (!data) return [];
    return alignedSeries(data, keys);
  }, [data, keys]);
  const panelRows = useMemo(() => {
    if (!data) return unitGroups.map(() => []);
    return unitGroups.map((group) =>
      sharedRows.some((row) => group.some((key) => typeof row[key] === "number"))
        ? sharedRows
        : [],
    );
  }, [data, sharedRows, unitGroups]);
  const hasAnyPoints = panelRows.some((panel) => panel.length > 0);
  const hoverRow = hoverDate
    ? sharedRows.find((row) => String(row.date) === hoverDate)
    : undefined;

  const hasSelection = Boolean(rangeFrom && rangeTo);

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Utvikling over tid</h2>
          <p className="text-[11px] text-slate-500">
            Inntil 4 metrikker · hold pekeren over en graf for å sammenligne samme dato · rull over y-aksen for å zoome
          </p>
        </div>
        {hasSelection ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-md bg-slate-100 px-2 py-1 text-[11px] font-medium text-slate-700">
              {formatRangeLabel(rangeFrom!, rangeTo!)}
            </span>
            <button
              type="button"
              onClick={onClearRange}
              className="rounded-md border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
            >
              Nullstill utvalg
            </button>
          </div>
        ) : null}
      </div>
      <div className="mt-2 flex flex-wrap gap-1">
        {available.map((m) => {
          const on = selected.includes(m);
          const label = getAnalysisMetricLabel(m, data?.series[m]);
          return (
            <button
              key={m}
              type="button"
              onClick={() => onToggleMetric(m)}
              className={
                on
                  ? "rounded-md bg-slate-900 px-2 py-1 text-[11px] font-medium text-white"
                  : "rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] text-slate-700"
              }
            >
              {label}
            </button>
          );
        })}
      </div>
      <div className="mt-3 space-y-3" onMouseLeave={() => setHoverDate(null)}>
        {!hasAnyPoints ? (
          <p className="flex h-64 items-center justify-center text-xs text-slate-500">
            Ingen tidsseriedata for valgt periode.
          </p>
        ) : (
          unitGroups.map((group, groupIndex) => {
            const groupRows = panelRows[groupIndex] || [];
            const unit = seriesMeta[group[0]]?.unit || "";
            const hasMeasuredGap = group.some((key) => seriesMeta[key]?.showGaps)
              && groupRows.some((row) => group.some((key) => seriesMeta[key]?.showGaps && row[key] == null));
            const isLast = groupIndex === unitGroups.length - 1;
            const panelKey = unit || group.join("-");
            const panelValues = timelineNumericValues(groupRows, group);
            const autoDomain = autoTimelineYDomain(panelValues);
            const dataRange = panelValues.length
              ? ([Math.min(...panelValues), Math.max(...panelValues)] as YDomain)
              : undefined;
            const yDomain = yDomains[panelKey];
            return (
              <div key={panelKey} data-unit-panel={unit || "ukjent"}>
                <p className="mb-1 text-[11px] font-medium text-slate-600">
                  {unit || "Ukjent enhet"}
                  {unitGroups.length > 1 ? " · eget panel" : ""}
                  {hasMeasuredGap ? " · hull er manglende målinger" : ""}
                </p>
                <div className="relative h-52 w-full">
                {groupRows.length === 0 ? (
                  <p className="flex h-full items-center justify-center text-xs text-slate-500">
                    Ingen målinger i {unit || "denne enheten"} for valgt periode.
                  </p>
                ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart
                    data={groupRows}
                    syncId={TIMELINE_SYNC_ID}
                    syncMethod="value"
                    margin={TIMELINE_MARGIN}
                    onMouseMove={(state) => {
                      const label = state?.activeLabel;
                      if (label) setHoverDate(String(label));
                    }}
                    onClick={(state) => {
                      const label = state?.activeLabel;
                      if (label && onSelectDate) onSelectDate(String(label));
                    }}
                  >
                    <ThemedCartesianGrid />
                    <ThemedXAxis
                      dataKey="date"
                      minTickGap={32}
                      tickFormatter={(v) => formatChartAxisDate(String(v), "dayMonth")}
                    />
                    <ThemedYAxis
                      width={TIMELINE_Y_AXIS_WIDTH}
                      unit={unit ? ` ${unit}` : undefined}
                      domain={yDomain}
                      allowDataOverflow={Boolean(yDomain)}
                      tickFormatter={(value) => formatTimelineYTick(Number(value))}
                    />
                    <ThemedTooltip
                      cursor={{ stroke: "#0f172a", strokeWidth: 1 }}
                      labelFormatter={(label) => formatChartTooltipDate(String(label))}
                      formatter={(value: any, name: any) => {
                        const meta = seriesMeta[String(name)];
                        const formatted =
                          value == null
                            ? "mangler"
                            : meta?.unit
                              ? formatWithUnit(Number(value), meta.unit, 1)
                              : String(value);
                        return [formatted, meta?.label || String(name)];
                      }}
                    />
                    <ThemedLegend
                      formatter={(value) => seriesMeta[String(value)]?.label || String(value)}
                    />
                    {group.map((key) => (
                      <Line
                        key={key}
                        type="monotone"
                        dataKey={key}
                        name={seriesMeta[key]?.label || key}
                        stroke={COLORS[keys.indexOf(key) % COLORS.length]}
                        dot={CHART_LINE.dot}
                        strokeWidth={CHART_LINE.strokeWidth}
                        connectNulls={!seriesMeta[key]?.showGaps}
                        activeDot={{ r: 4 }}
                      />
                    ))}
                    {hoverDate && hoverRow ? (
                      <ReferenceLine
                        x={hoverDate}
                        stroke="#0f172a"
                        strokeWidth={1}
                        ifOverflow="extendDomain"
                        label={
                          <HoverValueLabel
                            lines={group.map((key) => ({
                              text: `${seriesMeta[key]?.label || key}: ${formatHoverValue(
                                hoverRow[key],
                                seriesMeta[key]?.unit || "",
                              )}`,
                              color: COLORS[keys.indexOf(key) % COLORS.length],
                            }))}
                          />
                        }
                      />
                    ) : null}
                    {isLast ? (
                      <Brush
                        dataKey="date"
                        height={22}
                        stroke="#334155"
                        travellerWidth={8}
                        startIndex={
                          rangeFrom
                            ? Math.max(0, groupRows.findIndex((row) => String(row.date) >= rangeFrom))
                            : undefined
                        }
                        endIndex={
                          rangeTo
                            ? groupRows.reduce(
                                (found, row, index) => (String(row.date) <= rangeTo ? index : found),
                                groupRows.length - 1,
                              )
                            : undefined
                        }
                        tickFormatter={(v) => formatChartAxisDate(String(v), "dayMonth")}
                        onChange={(range) => {
                          if (!onRangeSelect || !range) return;
                          const startIndex = range.startIndex;
                          const endIndex = range.endIndex;
                          if (startIndex == null || endIndex == null) return;
                          const from = groupRows[startIndex]?.date;
                          const to = groupRows[endIndex]?.date;
                          if (!from || !to) return;
                          const nextFrom = String(from);
                          const nextTo = String(to);
                          const fullRange = startIndex === 0 && endIndex === groupRows.length - 1;
                          if (!rangeFrom && !rangeTo && fullRange) return;
                          if (rangeFrom === nextFrom && rangeTo === nextTo) return;
                          if (debounceRef.current) clearTimeout(debounceRef.current);
                          debounceRef.current = setTimeout(() => {
                            onRangeSelect(nextFrom, nextTo);
                          }, 250);
                        }}
                      />
                    ) : null}
                  </LineChart>
                </ResponsiveContainer>
                )}
                {groupRows.length > 0 && autoDomain ? (
                  <YAxisWheelTarget
                    width={TIMELINE_MARGIN.left + TIMELINE_Y_AXIS_WIDTH}
                    onZoom={(deltaY, anchorRatio) => {
                      setYDomains((current) => {
                        const base = current[panelKey] || autoDomain;
                        return {
                          ...current,
                          [panelKey]: zoomTimelineYDomain(
                            base,
                            deltaY,
                            anchorRatio,
                            autoDomain[1] - autoDomain[0],
                            dataRange,
                          ),
                        };
                      });
                    }}
                    onReset={() => {
                      setYDomains((current) => {
                        if (!(panelKey in current)) return current;
                        const next = { ...current };
                        delete next[panelKey];
                        return next;
                      });
                    }}
                  />
                ) : null}
                </div>
              </div>
            );
          })
        )}
      </div>
      {data?.note ? <p className="mt-2 text-[11px] text-slate-500">{data.note}</p> : null}
    </section>
  );
});
