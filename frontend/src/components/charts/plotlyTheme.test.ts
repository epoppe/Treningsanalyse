import { buildPlotlyLayout, buildPlotlyTraces } from "./plotlyTheme";
import { SERIES_COLORS } from "./chartTheme";

describe("plotly chart theme", () => {
  it("uses Norwegian date ticks and keeps missing values as gaps", () => {
    const layout = buildPlotlyLayout({
      title: "Puls over tid",
      yAxisTitle: "Puls (bpm)",
      xIsDate: true,
    });
    expect(layout.xaxis.tickformat).toBe("%d.%m\n%H:%M");
    expect(layout.yaxis.showgrid).toBe(true);
    expect(layout.xaxis.showgrid).toBe(false);

    const traces = buildPlotlyTraces({
      data: [
        { timestamp: "2026-12-26T07:38:22", heart_rate: 120 },
        { timestamp: "2026-12-26T07:38:23", heart_rate: null },
        { timestamp: "2026-12-26T07:38:24", heart_rate: 122 },
      ],
      xKey: "timestamp",
      yKeys: ["heart_rate"],
      yAxisTitle: "Puls (bpm)",
    });
    expect(traces[0].y).toEqual([120, null, 122]);
    expect(traces[0].connectgaps).toBe(false);
    expect(traces[0].line.color).toBe(SERIES_COLORS.heartRate);
  });
});
