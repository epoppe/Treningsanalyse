import {
  alignTimelineRows,
  autoTimelineYDomain,
  formatTimelineYTick,
  groupSeriesByUnit,
  insertGapNulls,
  seriesShowsGaps,
  sharesRawAxis,
  zoomTimelineYDomain,
} from "./timelineSeries";

describe("timeline unit panels", () => {
  it("never puts incompatible units on one raw axis", () => {
    const groups = groupSeriesByUnit(["fitness.ctl", "cardio.hrv_7d", "running.critical_speed"], {
      "fitness.ctl": { unit: "load" },
      "cardio.hrv_7d": { unit: "ms" },
      "running.critical_speed": { unit: "km/h" },
    });
    expect(groups).toHaveLength(3);
    expect(sharesRawAxis(groups)).toBe(false);
    expect(groups.every((group) => new Set(group.map((key) => key)).size === group.length)).toBe(true);
  });

  it("keeps the same unit together", () => {
    const groups = groupSeriesByUnit(["running.speed_5m_hist", "running.critical_speed"], {
      "running.speed_5m_hist": { unit: "km/h" },
      "running.critical_speed": { unit: "km/h" },
    });
    expect(sharesRawAxis(groups)).toBe(true);
  });

  it("shows holes in a daily series and not in a snapshot", () => {
    expect(seriesShowsGaps({ temporal_semantics: "rolling_mean", native_cadence_days: 1, show_gaps: true })).toBe(
      true,
    );
    expect(seriesShowsGaps({ temporal_semantics: "snapshot", show_gaps: false })).toBe(false);
    const rows = insertGapNulls(
      [
        { date: "2026-09-01", value: 40 },
        { date: "2026-09-03", value: 42 },
      ],
      true,
    );
    expect(rows.map((row) => row.value)).toEqual([40, null, 42]);
  });

  it("aligns every series on the same dates", () => {
    const rows = alignTimelineRows({
      hrv: [
        { date: "2026-09-01", value: 40 },
        { date: "2026-09-03", value: 42 },
      ],
      speed: [{ date: "2026-09-02", value: 12 }],
    });
    expect(rows.map((row) => row.date)).toEqual(["2026-09-01", "2026-09-02", "2026-09-03"]);
    expect(rows[1]).toEqual({ date: "2026-09-02", hrv: null, speed: 12 });
  });

  it("zooms the y-axis around the hovered value and keeps a usable span", () => {
    const base = autoTimelineYDomain([10, 12]);
    expect(base?.[0]).toBeGreaterThan(0);
    expect(base?.[0]).toBeLessThan(10);
    expect(base?.[1]).toBeGreaterThan(12);
    expect((base?.[1] ?? 0) - (base?.[0] ?? 0)).toBeGreaterThan(2);
    const zoomed = zoomTimelineYDomain(base!, -1, 0.9, base![1] - base![0]);
    expect(zoomed[1] - zoomed[0]).toBeLessThan(base![1] - base![0]);
    expect(zoomed[0]).toBeGreaterThan(base![0]);
    const widened = zoomTimelineYDomain(zoomed, 1, 0.5, base![1] - base![0]);
    expect(widened[1] - widened[0]).toBeGreaterThan(zoomed[1] - zoomed[0]);
    const kept = zoomTimelineYDomain([0, 12], -1, 0.05, 12, [10, 12]);
    expect(kept[1]).toBeGreaterThanOrEqual(10);
    expect(formatTimelineYTick(10.5)).toBe("10.5");
    expect(formatTimelineYTick(312, "s/km")).toBe("5:12");
    expect(formatTimelineYTick(5.2, "min/km")).toBe("5:12");
  });
});
