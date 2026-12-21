import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import TrainingResponseScatter, { ScatterTooltipContent } from "./TrainingResponseScatter";
import {
  buildTrainingResponseScatterPoints,
  formatPaceLabel,
  paceSecondsForDisplay,
  scatterDomain,
} from "./trainingResponseScatterUtils";
import { formatPace } from "./SegmentSpeedAtHr";
import type { SpeedResponseBlock } from "@/types/analysis";

jest.mock("recharts", () => ({
  ...jest.requireActual("recharts"),
  ResponsiveContainer: ({ children }: { children: React.ReactElement }) =>
    React.cloneElement(children, { width: 680, height: 280 }),
}));

function block(overrides: Partial<SpeedResponseBlock> = {}): SpeedResponseBlock {
  return {
    start_date: "2026-03-01",
    end_date: "2026-05-09",
    reference_start: "2026-03-01",
    reference_end: "2026-03-21",
    load_start: "2026-03-22",
    load_end: "2026-04-18",
    follow_start: "2026-04-19",
    follow_end: "2026-05-09",
    valid: true,
    threshold_valid: true,
    vo2_valid: true,
    easy_volume_valid: true,
    threshold_session_count: 6,
    vo2_session_count: 2,
    long_aerobic_minutes: 180,
    easy_session_minutes_per_week: 140,
    average_weekly_tss: 315,
    speed_before_kmh: 11.8,
    speed_after_kmh: 12.3,
    speed_change_kmh: 0.5,
    speed_change_pct: 4.24,
    ...overrides,
  };
}

const view = {
  blocks: [block(), block({ start_date: "2026-05-10", end_date: "2026-07-18", threshold_session_count: 2, speed_change_pct: -1.5, speed_before_kmh: 12, speed_after_kmh: 11.82 })],
  spearmanRho: 0.38,
  status: "VALID",
  validBlockCount: 2,
  qualityReasons: [],
};

it("viser tooltip med periode, eksponering, fart og tempo", () => {
  const point = buildTrainingResponseScatterPoints(view.blocks, "threshold")[0];
  render(<ScatterTooltipContent point={point} targetHr={150} />);
  expect(screen.getByText("1. mars – 9. mai 2026")).toBeInTheDocument();
  expect(screen.getByText("Terskeløkter: 6")).toBeInTheDocument();
  expect(screen.getByText("Ukentlig TSS: 315")).toBeInTheDocument();
  expect(screen.getByText("Fart før: 11,8 km/t")).toBeInTheDocument();
  expect(screen.getByText("Fart etter: 12,3 km/t")).toBeInTheDocument();
  expect(screen.getByText("Tempo før: 5:05 min/km")).toBeInTheDocument();
  expect(screen.getByText("Endring: +4,24 %")).toBeInTheDocument();
});

it("velger og fjerner en analyseperiode fra tabellen", () => {
  render(<TrainingResponseScatter variable="threshold" title="Terskeltrening" targetHr={150} selected={view} />);
  fireEvent.click(screen.getByRole("button", { name: "Vis analyseperioder som tabell" }));
  fireEvent.click(screen.getByRole("button", { name: "1. mars – 9. mai 2026" }));
  expect(screen.getByText("Valgt analyseperiode")).toBeInTheDocument();
  expect(screen.getByText("Referanseperiode: 1. mars – 21. mars 2026")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Fjern markering" }));
  expect(screen.queryByText("Valgt analyseperiode")).not.toBeInTheDocument();
});

it("viser ett datapunkt uten å påstå et mønster", () => {
  render(
    <TrainingResponseScatter
      variable="easy"
      title="Rolig løpsvolum"
      targetHr={150}
      selected={{ ...view, blocks: [block()], spearmanRho: null, status: "INSUFFICIENT_DATA", validBlockCount: 1 }}
    />,
  );
  expect(screen.getByText("Det er for få observasjoner til å undersøke et mønster.")).toBeInTheDocument();
  expect(screen.getByText("Valgt analyseperiode")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Fjern markering" }));
  expect(screen.queryByText("Valgt analyseperiode")).not.toBeInTheDocument();
});

it("viser tomtilstand når ingen punkter er gyldige", () => {
  render(
    <TrainingResponseScatter
      variable="threshold"
      title="Terskeltrening"
      targetHr={150}
      selected={{ blocks: [], spearmanRho: null, status: "INSUFFICIENT_DATA", validBlockCount: 0, qualityReasons: ["For få godkjente analyseblokker"] }}
    />,
  );
  expect(screen.getByText("Ingen gyldige analyseperioder å vise.")).toBeInTheDocument();
  expect(screen.getByText("For få godkjente analyseblokker")).toBeInTheDocument();

});

it("viser diagram og begrensning når korrelasjonen mangler men periodene finnes", () => {
  render(
    <TrainingResponseScatter
      variable="threshold"
      title="Terskeltrening"
      targetHr={150}
      selected={{ ...view, spearmanRho: null, status: "INSUFFICIENT_DATA", qualityReasons: ["For liten variasjon i antall terskeløkter"] }}
    />,
  );
  expect(screen.getByTestId("scatter-threshold")).toBeInTheDocument();
  expect(screen.getByText(/dokumenterer ikke en sammenheng/)).toBeInTheDocument();
  expect(screen.getByText("For liten variasjon i antall terskeløkter")).toBeInTheDocument();
  expect(screen.getByText("Korrelasjon: Ikke beregnet · 2 analyseperioder i diagrammet")).toBeInTheDocument();
});

it("bytter mellom standardanalyse og valgt analyse", () => {
  render(
    <TrainingResponseScatter
      variable="threshold"
      title="Terskeltrening"
      targetHr={150}
      selected={{
        ...view,
        spearmanRho: 0.61,
        validBlockCount: 1,
        blocks: [block({
          start_date: "2026-07-19",
          end_date: "2026-09-26",
          threshold_session_count: 4,
          speed_change_pct: 2,
        })],
      }}
      baseline={view}
    />,
  );
  expect(screen.getByRole("button", { name: "Valgt analyse" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText("Korrelasjon: +0,61 · 1 analyseperioder i diagrammet")).toBeInTheDocument();
  expect(screen.getByText("Analyseperiode: 19. juli – 26. september 2026")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Standardanalyse" }));
  expect(screen.getByText("Korrelasjon: +0,38 · 2 analyseperioder i diagrammet")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Vis analyseperioder som tabell" }));
  expect(screen.getByRole("button", { name: "1. mars – 9. mai 2026" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "19. juli – 26. september 2026" })).not.toBeInTheDocument();
});

it("bruker riktig X-verdi for alle treningsvariabler og speed_change_pct som Y", () => {
  const blocks = [block({ near_lt2_minutes_per_week: 22.5, threshold_time_valid: true })];
  expect(buildTrainingResponseScatterPoints(blocks, "load")[0].x).toBe(315);
  expect(buildTrainingResponseScatterPoints(blocks, "threshold")[0].x).toBe(6);
  expect(buildTrainingResponseScatterPoints(blocks, "thresholdTime")[0].x).toBe(22.5);
  expect(buildTrainingResponseScatterPoints(blocks, "vo2")[0].x).toBe(2);
  expect(buildTrainingResponseScatterPoints(blocks, "easy")[0].x).toBe(140);
  expect(buildTrainingResponseScatterPoints(blocks, "long")[0].x).toBe(180);
  expect(buildTrainingResponseScatterPoints(blocks, "threshold")[0].y).toBe(4.24);
  expect(buildTrainingResponseScatterPoints(blocks, "thresholdTime")[0].y).toBe(4.24);
});

it("velger bare blokker som er gyldige for variabelen", () => {
  const blocks = [
    block({ start_date: "2026-01-01", threshold_valid: true, vo2_valid: false }),
    block({ start_date: "2026-03-12", threshold_valid: false, vo2_valid: true, threshold_session_count: 1 }),
  ];
  expect(buildTrainingResponseScatterPoints(blocks, "threshold")).toHaveLength(1);
  expect(buildTrainingResponseScatterPoints(blocks, "vo2")[0].startDate).toBe("2026-03-12");
});

it("behandler null økter og null prosent som gyldige observasjoner", () => {
  const points = buildTrainingResponseScatterPoints([
    block({ threshold_session_count: 0, speed_change_pct: 0 }),
  ], "threshold");
  expect(points).toHaveLength(1);
  expect(points[0].x).toBe(0);
  expect(points[0].y).toBe(0);
});

it("beholder negative prestasjonsendringer og utelater ugyldige tall", () => {
  expect(buildTrainingResponseScatterPoints([block({ speed_change_pct: -2.5 })], "load")[0].y).toBe(-2.5);
  expect(buildTrainingResponseScatterPoints([
    block({ threshold_session_count: null }),
    block({ start_date: "2026-03-12", speed_change_pct: Number.NaN }),
    block({ start_date: "2026-05-21", speed_change_pct: Number.POSITIVE_INFINITY }),
  ], "threshold")).toHaveLength(0);
});

it("markerer sammenfallende koordinater uten å flytte punktene", () => {
  const points = buildTrainingResponseScatterPoints([
    block({ start_date: "2026-01-01", end_date: "2026-03-11", threshold_session_count: 3, speed_change_pct: 1.2 }),
    block({ start_date: "2026-03-12", end_date: "2026-05-20", threshold_session_count: 3, speed_change_pct: 1.2 }),
  ], "threshold");
  expect(points[0].coincidentCount).toBe(2);
  expect(points[0].x).toBe(points[1].x);
});

it("konverterer km/t til tempo og avrunder sekunder uten 4:60", () => {
  expect(paceSecondsForDisplay(12, null)).toBeCloseTo(300);
  expect(formatPace(359.6)).toBe("6:00");
  expect(formatPaceLabel(299.6)).toBe("5:00 min/km");
});

it("lar Y-domenet alltid inkludere null og gir lesbart domene uten variasjon", () => {
  const positive = scatterDomain([2, 4], true, false);
  expect(positive[0]).toBeLessThanOrEqual(0);
  const flat = scatterDomain([0, 0], true, false);
  expect(flat[0]).toBeLessThan(0);
  expect(flat[1]).toBeGreaterThan(0);
  expect(scatterDomain([0, 2], false, true, true)[0]).toBe(0);
});

it("velger punkt med tastatur og viser sammenfallende perioder", () => {
  const blocks = [
    block({ start_date: "2026-01-01", end_date: "2026-03-11", threshold_session_count: 3, speed_change_pct: 1.2 }),
    block({ start_date: "2026-03-12", end_date: "2026-05-20", threshold_session_count: 3, speed_change_pct: 1.2 }),
  ];
  render(
    <TrainingResponseScatter
      variable="threshold"
      title="Terskeltrening"
      targetHr={150}
      selected={{ ...view, blocks, validBlockCount: 2 }}
    />,
  );
  const point = screen.getAllByRole("button", { name: /1\. januar – 11\. mars 2026/ })[0];
  fireEvent.keyDown(point, { key: "Enter" });
  expect(screen.getByText("Valgt analyseperiode")).toBeInTheDocument();
  expect(screen.getByText("2 analyseperioder har samme plassering.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "12. mars – 20. mai 2026" }));
  expect(screen.getByText("Analyseperiode: 12. mars – 20. mai 2026")).toBeInTheDocument();
});
