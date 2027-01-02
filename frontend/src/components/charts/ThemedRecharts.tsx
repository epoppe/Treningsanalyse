"use client";

import { Component, type ComponentProps } from "react";
import {
  CartesianGrid,
  Legend,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  CHART_AXIS,
  CHART_GRID,
  CHART_LEGEND,
  CHART_MARGIN,
  CHART_TOOLTIP,
} from "./chartTheme";

export { CHART_MARGIN, chartColor, seriesColor, yearComparisonColors } from "./chartTheme";

/**
 * Recharts 2.x registers X/Y axes from children by displayName + defaultProps.
 * Function wrappers that return <XAxis/> break axis context — subclass instead.
 */
export const ThemedXAxis = class ThemedXAxis extends XAxis {
  static displayName = "XAxis";
  static defaultProps = {
    ...XAxis.defaultProps,
    tick: CHART_AXIS.tick,
    axisLine: { stroke: CHART_AXIS.stroke },
    tickLine: { stroke: CHART_AXIS.stroke },
    minTickGap: 24,
  };
} as typeof XAxis;

export const ThemedYAxis = class ThemedYAxis extends YAxis {
  static displayName = "YAxis";
  static defaultProps = {
    ...YAxis.defaultProps,
    width: 48,
    tick: CHART_AXIS.tick,
    axisLine: { stroke: CHART_AXIS.stroke },
    tickLine: { stroke: CHART_AXIS.stroke },
    tickCount: 5,
    domain: ["auto", "auto"],
  };
} as typeof YAxis;

/**
 * Recharts finner rutenett, tooltip og forklaring via displayName.
 * Uten riktig navn blir komponenten hoppet over, og musehover viser verken
 * loddrett strek eller verdier.
 */
export function ThemedCartesianGrid(props: ComponentProps<typeof CartesianGrid>) {
  return <CartesianGrid {...CHART_GRID} {...props} />;
}
ThemedCartesianGrid.displayName = "CartesianGrid";

const TOOLTIP_CURSOR = { stroke: "#0f172a", strokeWidth: 1 };

export class ThemedTooltip extends Component<ComponentProps<typeof Tooltip>> {
  static displayName = "Tooltip";
  // Recharts tegner den loddrette musestreken fra tooltip-elementets props/defaultProps.
  static defaultProps = {
    cursor: TOOLTIP_CURSOR,
  };

  render() {
    return (
      <Tooltip
        contentStyle={CHART_TOOLTIP.contentStyle}
        labelStyle={CHART_TOOLTIP.labelStyle}
        itemStyle={CHART_TOOLTIP.itemStyle}
        allowEscapeViewBox={{ x: false, y: false }}
        wrapperStyle={{ zIndex: 30, outline: "none" }}
        cursor={TOOLTIP_CURSOR}
        {...this.props}
      />
    );
  }
}

export function ThemedLegend(props: Omit<ComponentProps<typeof Legend>, "ref">) {
  return <Legend wrapperStyle={CHART_LEGEND.wrapperStyle} {...props} />;
}
// Recharts finner Legend bare når displayName er "Legend".
ThemedLegend.displayName = "Legend";

/** Spreadable props for gradual legacy migration */
export const themedGridProps = CHART_GRID;
export const themedAxisTick = CHART_AXIS.tick;
export const themedTooltipContentStyle = CHART_TOOLTIP.contentStyle;
export const themedLegendWrapperStyle = CHART_LEGEND.wrapperStyle;
