"use client";

import { useEffect, useMemo, useState } from "react";
import {
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CHART_AXIS, CHART_GRID, CHART_PRIMARY } from "@/components/charts/chartTheme";
import { useChartYAxis } from "@/components/charts/ChartYAxisControls";
import { blockIdentity, type BlockValidity, type TrainingResponseVariableId } from "@/components/analysis/trainingResponseBasis";
import {
  SCATTER_EXPOSURE,
  buildTrainingResponseScatterPoints,
  coincidentPoints,
  formatNbNumber,
  formatOptionalRange,
  formatPaceLabel,
  formatPeriodRange,
  formatSignedNumber,
  formatSignedPercent,
  scatterDomain,
  type ScatterExposure,
  type TrainingResponseScatterPoint,
} from "@/components/analysis/trainingResponseScatterUtils";
import type { SpeedResponseBlock } from "@/types/analysis";

export interface ScatterAnalysisView {
  blocks?: SpeedResponseBlock[];
  spearmanRho: number | null;
  status: string | null;
  validBlockCount: number | null;
  qualityReasons: string[];
}

interface TrainingResponseScatterProps {
  variable: TrainingResponseVariableId;
  title: string;
  targetHr: number;
  selected: ScatterAnalysisView;
  baseline?: ScatterAnalysisView;
  comparisonBasis?: "selected" | "baseline";
  onComparisonBasisChange?: (basis: "selected" | "baseline") => void;
  exposure?: ScatterExposure;
  validity?: BlockValidity;
}

function formatRho(value: number) {
  const formatted = new Intl.NumberFormat("nb-NO", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Math.abs(value));
  if (value > 0) return `+${formatted}`;
  if (value < 0) return `−${formatted}`;
  return formatted;
}

function DetailLine({ label, value }: { label: string; value: string | null }) {
  if (!value) return null;
  return <p>{label}: {value}</p>;
}

export function ScatterTooltipContent({
  point,
  targetHr,
}: {
  point: TrainingResponseScatterPoint;
  targetHr: number;
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-700 shadow-sm">
      <p className="font-medium text-slate-900">{formatPeriodRange(point.startDate, point.endDate)}</p>
      <p>{point.exposureLabel}: {formatNbNumber(point.x, point.exposureLabel.includes("økter") ? 0 : 1)}</p>
      {point.averageWeeklyTss != null && point.exposureLabel !== "Ukentlig TSS" ? (
        <p>Ukentlig TSS: {formatNbNumber(point.averageWeeklyTss, 1)}</p>
      ) : null}
      {point.speedBeforeKmh != null ? <p>Fart før: {formatNbNumber(point.speedBeforeKmh, 1)} km/t</p> : null}
      {point.speedAfterKmh != null ? <p>Fart etter: {formatNbNumber(point.speedAfterKmh, 1)} km/t</p> : null}
      {formatPaceLabel(point.paceBeforeSeconds) ? <p>Tempo før: {formatPaceLabel(point.paceBeforeSeconds)}</p> : null}
      {formatPaceLabel(point.paceAfterSeconds) ? <p>Tempo etter: {formatPaceLabel(point.paceAfterSeconds)}</p> : null}
      <p>Endring: {formatSignedPercent(point.speedChangePct)}</p>
      <p>Målpuls: {targetHr} bpm</p>
      {point.coincidentCount > 1 ? <p>{point.coincidentCount} analyseperioder ligger på samme sted.</p> : null}
    </div>
  );
}

function PeriodDetails({
  point,
  title,
  targetHr,
  siblings,
  onSelect,
  onClear,
}: {
  point: TrainingResponseScatterPoint;
  title: string;
  targetHr: number;
  siblings: TrainingResponseScatterPoint[];
  onSelect: (id: string) => void;
  onClear: () => void;
}) {
  return (
    <div className="mt-2 space-y-1 rounded-lg border border-slate-200 p-3 text-xs text-slate-700">
      <p className="font-medium text-slate-900">Valgt analyseperiode</p>
      <DetailLine label="Analyseperiode" value={formatPeriodRange(point.startDate, point.endDate)} />
      <DetailLine label="Referanseperiode" value={formatOptionalRange(point.referenceStart, point.referenceEnd)} />
      <DetailLine label="Belastningsperiode" value={formatOptionalRange(point.loadStart, point.loadEnd)} />
      <DetailLine label="Oppfølgingsperiode" value={formatOptionalRange(point.followStart, point.followEnd)} />
      <p>Målpuls: {targetHr} bpm</p>
      <p>Treningsvariabel: {title}</p>
      <DetailLine
        label="Gjennomsnittlig ukentlig TSS"
        value={point.averageWeeklyTss == null ? null : formatNbNumber(point.averageWeeklyTss, 1)}
      />
      <DetailLine
        label="Løpsfart før"
        value={point.speedBeforeKmh == null ? null : `${formatNbNumber(point.speedBeforeKmh, 1)} km/t`}
      />
      <DetailLine
        label="Løpsfart etter"
        value={point.speedAfterKmh == null ? null : `${formatNbNumber(point.speedAfterKmh, 1)} km/t`}
      />
      <DetailLine label="Tempo før" value={formatPaceLabel(point.paceBeforeSeconds)} />
      <DetailLine label="Tempo etter" value={formatPaceLabel(point.paceAfterSeconds)} />
      <DetailLine
        label="Endring i km/t"
        value={point.speedChangeKmh == null ? null : formatSignedNumber(point.speedChangeKmh, 2)}
      />
      <p>Endring i prosent: {formatSignedPercent(point.speedChangePct)}</p>
      {siblings.length > 1 ? (
        <div className="space-y-1">
          <p>{siblings.length} analyseperioder har samme plassering.</p>
          {siblings.map((item) => (
            <button
              key={item.id}
              type="button"
              className="block text-left underline"
              aria-pressed={item.id === point.id}
              onClick={() => onSelect(item.id)}
            >
              {formatPeriodRange(item.startDate, item.endDate)}
            </button>
          ))}
        </div>
      ) : null}
      <button type="button" className="underline" onClick={onClear}>Fjern markering</button>
    </div>
  );
}

export default function TrainingResponseScatter({
  variable,
  title,
  targetHr,
  selected,
  baseline,
  comparisonBasis,
  onComparisonBasisChange,
  exposure: exposureOverride,
  validity,
}: TrainingResponseScatterProps) {
  const [internalBasis, setInternalBasis] = useState<"selected" | "baseline">("selected");
  const basis = comparisonBasis ?? internalBasis;
  const setBasis = (next: "selected" | "baseline") => {
    if (onComparisonBasisChange) onComparisonBasisChange(next);
    else setInternalBasis(next);
  };
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [singleDismissed, setSingleDismissed] = useState(false);
  const [tableOpen, setTableOpen] = useState(false);
  const comparing = Boolean(baseline);
  const active = comparing && basis === "baseline" && baseline ? baseline : selected;
  const blockKey = (active.blocks || []).map((block) => blockIdentity(block)).join(";");

  useEffect(() => {
    setSelectedId(null);
    setSingleDismissed(false);
  }, [blockKey, basis, targetHr]);
  const exposure = exposureOverride || SCATTER_EXPOSURE[variable];
  const scatterOptions = useMemo(() => ({ exposure, validity }), [exposure, validity]);
  const points = useMemo(
    () => buildTrainingResponseScatterPoints(active.blocks, variable, scatterOptions),
    [active.blocks, variable, scatterOptions],
  );
  const baselinePoints = useMemo(
    () => (baseline ? buildTrainingResponseScatterPoints(baseline.blocks, variable, scatterOptions) : []),
    [baseline, variable, scatterOptions],
  );
  const selectedPoints = useMemo(
    () => buildTrainingResponseScatterPoints(selected.blocks, variable, scatterOptions),
    [selected.blocks, variable, scatterOptions],
  );
  const domainPoints = comparing ? [...selectedPoints, ...baselinePoints] : points;
  const xDomain = scatterDomain(domainPoints.map((point) => point.x), false, exposure.integer, true);
  const yAxis = useChartYAxis(domainPoints.map((point) => point.y));
  const yDomain = yAxis.domain;
  const chosen = points.find((point) => point.id === selectedId)
    || (points.length === 1 && !singleDismissed ? points[0] : null);
  const correlationValid = active.status === "VALID" && active.spearmanRho != null;

  const selectPoint = (id: string) => {
    setSelectedId(id);
    setSingleDismissed(false);
  };
  const clearPoint = () => {
    setSelectedId(null);
    setSingleDismissed(true);
  };

  return (
    <div className="mt-3 space-y-2">
      {comparing ? (
        <div className="flex flex-wrap gap-2" role="group" aria-label={`Analysegrunnlag for ${title}`}>
          <button
            type="button"
            aria-pressed={basis === "baseline"}
            className={`rounded-md px-2 py-1 text-xs ${basis === "baseline" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}
            onClick={() => {
              setBasis("baseline");
              setSelectedId(null);
            }}
          >
            Standardanalyse
          </button>
          <button
            type="button"
            aria-pressed={basis === "selected"}
            className={`rounded-md px-2 py-1 text-xs ${basis === "selected" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"}`}
            onClick={() => {
              setBasis("selected");
              setSelectedId(null);
            }}
          >
            Valgt analyse
          </button>
        </div>
      ) : null}

      <p className="text-xs text-slate-600">
        Korrelasjon: {correlationValid ? formatRho(active.spearmanRho as number) : "Ikke beregnet"}
        {" · "}
        {points.length} analyseperioder i diagrammet
      </p>
      {active.validBlockCount != null && active.validBlockCount !== points.length ? (
        <p className="text-xs text-slate-500">
          Diagrammet viser {points.length} analyseperioder. Analysen rapporterer {active.validBlockCount} gyldige analyseblokker.
        </p>
      ) : null}
      {!correlationValid && points.length >= 2 ? (
        <p className="text-xs text-slate-500">
          Datagrunnlaget er ikke tilstrekkelig for korrelasjon. Punktene viser enkeltperioder og dokumenterer ikke en sammenheng.
        </p>
      ) : null}
      {!correlationValid && points.length > 0 && active.qualityReasons[0] ? (
        <p className="text-xs text-slate-500">{active.qualityReasons[0]}</p>
      ) : null}
      {points.length === 1 ? (
        <p className="text-xs text-slate-500">Det er for få observasjoner til å undersøke et mønster.</p>
      ) : null}

      {points.length === 0 ? (
        <div className="text-xs text-slate-600">
          <p>Ingen gyldige analyseperioder å vise.</p>
          {active.qualityReasons[0] ? <p>{active.qualityReasons[0]}</p> : null}
        </div>
      ) : (
        <>
        <p className="text-xs text-slate-600">
          Vannrett akse: {exposure.axisTitle}. Loddrett akse: Endring i løpsfart ved {targetHr} bpm (%).
        </p>
        {yAxis.controls}
        <div className="h-[260px] w-full sm:h-[300px]" data-testid={`scatter-${variable}`}>
          <ResponsiveContainer width="100%" height="100%">
            <ScatterChart margin={{ top: 12, right: 16, left: 4, bottom: 28 }}>
              <CartesianGrid strokeDasharray={CHART_GRID.strokeDasharray} stroke={CHART_GRID.stroke} />
              <XAxis
                type="number"
                dataKey="x"
                domain={xDomain}
                padding={{ left: 12, right: 12 }}
                allowDecimals={!exposure.integer}
                tick={CHART_AXIS.tick}
                stroke={CHART_AXIS.stroke}
                tickFormatter={(value) => formatNbNumber(Number(value), exposure.integer ? 0 : 1)}
                label={{ value: exposure.axisTitle, position: "insideBottom", offset: -16, fontSize: 11, fill: "#475569" }}
              />
              <YAxis
                type="number"
                dataKey="y"
                domain={yDomain}
                allowDataOverflow={yAxis.allowDataOverflow}
                padding={{ top: 10, bottom: 10 }}
                tick={CHART_AXIS.tick}
                stroke={CHART_AXIS.stroke}
                width={36}
                tickFormatter={(value) => formatNbNumber(Number(value), 1)}
              />
              <ReferenceLine y={0} stroke="#0f172a" strokeWidth={1.5} />
              <Tooltip
                cursor={{ strokeDasharray: "3 3" }}
                content={({ payload }) => {
                  const point = payload?.[0]?.payload as TrainingResponseScatterPoint | undefined;
                  if (!point) return null;
                  return <ScatterTooltipContent point={point} targetHr={targetHr} />;
                }}
              />
              <Scatter
                data={points}
                fill={CHART_PRIMARY}
                isAnimationActive={false}
                shape={(props: { cx?: number; cy?: number; payload?: TrainingResponseScatterPoint }) => {
                  const point = props.payload;
                  if (!point || props.cx == null || props.cy == null) return <g />;
                  const activePoint = point.id === chosen?.id;
                  return (
                    <g>
                      <circle
                        cx={props.cx}
                        cy={props.cy}
                        r={activePoint ? 7 : 5}
                        fill={CHART_PRIMARY}
                        stroke={activePoint ? "#0f172a" : "#ffffff"}
                        strokeWidth={activePoint ? 2 : 1}
                        role="button"
                        tabIndex={0}
                        aria-label={`${formatPeriodRange(point.startDate, point.endDate)}, ${point.exposureLabel} ${formatNbNumber(point.x, exposure.integer ? 0 : 1)}, endring ${formatSignedPercent(point.y)}`}
                        aria-pressed={activePoint}
                        onClick={() => selectPoint(point.id)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            selectPoint(point.id);
                          }
                        }}
                      />
                      {point.coincidentCount > 1 ? (
                        <text x={props.cx + 8} y={props.cy - 8} fontSize={10} fill="#334155">{point.coincidentCount}</text>
                      ) : null}
                    </g>
                  );
                }}
              />
            </ScatterChart>
          </ResponsiveContainer>
        </div>
        </>
      )}

      {chosen ? (
        <PeriodDetails
          point={chosen}
          title={title}
          targetHr={targetHr}
          siblings={coincidentPoints(points, chosen)}
          onSelect={selectPoint}
          onClear={clearPoint}
        />
      ) : null}

      {points.length > 0 ? (
        <>
          <button
            type="button"
            className="text-xs font-medium text-slate-700 underline"
            aria-expanded={tableOpen}
            onClick={() => setTableOpen((open) => !open)}
          >
            {tableOpen ? "Skjul analyseperioder" : "Vis analyseperioder som tabell"}
          </button>
          {tableOpen ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs text-slate-700">
                <thead>
                  <tr>
                    <th className="py-1 pr-2 font-medium">Periode</th>
                    <th className="py-1 pr-2 font-medium">{exposure.valueLabel}</th>
                    <th className="py-1 pr-2 font-medium">Fart før</th>
                    <th className="py-1 pr-2 font-medium">Fart etter</th>
                    <th className="py-1 font-medium">Endring i prosent</th>
                  </tr>
                </thead>
                <tbody>
                  {points.map((point) => (
                    <tr key={point.id} className={point.id === selectedId ? "bg-slate-100" : undefined}>
                      <td className="py-1 pr-2">
                        <button
                          type="button"
                          className="text-left underline"
                          aria-pressed={point.id === selectedId}
                          onClick={() => selectPoint(point.id)}
                        >
                          {formatPeriodRange(point.startDate, point.endDate)}
                        </button>
                      </td>
                      <td className="py-1 pr-2">{formatNbNumber(point.x, exposure.integer ? 0 : 1)}</td>
                      <td className="py-1 pr-2">{point.speedBeforeKmh == null ? "—" : `${formatNbNumber(point.speedBeforeKmh, 1)} km/t`}</td>
                      <td className="py-1 pr-2">{point.speedAfterKmh == null ? "—" : `${formatNbNumber(point.speedAfterKmh, 1)} km/t`}</td>
                      <td className="py-1">{formatSignedPercent(point.speedChangePct)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </>
      ) : null}

      <p className="text-xs text-slate-500">
        Hvert punkt representerer en analyseperiode på 70 dager. Den vannrette aksen viser treningen i belastningsperioden.
        Den loddrette aksen viser endringen i løpsfart ved samme puls.
      </p>
      <p className="text-xs text-slate-500">Punkter over null viser høyere løpsfart i oppfølgingsperioden.</p>
    </div>
  );
}
