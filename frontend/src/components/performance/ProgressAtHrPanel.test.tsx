import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import ProgressAtHrPanel from "./ProgressAtHrPanel";

jest.mock("recharts", () => ({
  ...jest.requireActual("recharts"),
  ResponsiveContainer: ({ children }: { children: React.ReactElement }) =>
    React.cloneElement(children, { width: 680, height: 320 }),
}));

const payload = {
  targetHr: 140,
  hrToleranceBpm: 5,
  years: 10,
  rollingDays: 90,
  asOf: "2027-01-02",
  from: "2017-01-03",
  summary: "Fremgang ved 140 bpm vises for de siste 10 årene, med glidende snitt for siste 3 måneder.",
  method: "Glidende snitt er gjennomsnittet av observasjonene i de siste 90 dagene.",
  sameSegment: {
    referenceSpeedKmh: 8.2,
    repeatedSegments: 8,
    latest: { date: "2027-01-02", rollingMeanKmh: 8.1, activities: 2, segments: 2 },
    yearAgo: { date: "2026-01-02", rollingMeanKmh: 8.3, activities: 3, segments: 2 },
    points: [
      { date: "2026-01-31", rollingMeanKmh: 8.3, activities: 3, segments: 2 },
      { date: "2027-01-02", rollingMeanKmh: 8.1, activities: 2, segments: 2 },
    ],
  },
  flatSpeed: {
    latest: { date: "2027-01-02", rollingMeanKmh: 9.0, activities: 2 },
    yearAgo: { date: "2026-01-02", rollingMeanKmh: 9.2, activities: 2 },
    points: [
      { date: "2026-01-31", rollingMeanKmh: 9.2, activities: 2 },
      { date: "2027-01-02", rollingMeanKmh: 9.0, activities: 2 },
    ],
  },
  comparableSegments: {
    currentFrom: "2026-01-03",
    currentTo: "2027-01-02",
    referenceFrom: "2025-01-03",
    referenceTo: "2026-01-02",
    sharedCount: 1,
    medianChangePct: -1.2,
    segments: [
      {
        segmentId: "segment-0010",
        name: "Motbakke – 268 m – 3,5 %",
        referenceSpeedKmh: 8.05,
        currentSpeedKmh: 7.66,
        changePct: -4.8,
        referenceObservations: 3,
        currentObservations: 2,
      },
    ],
  },
};

describe("ProgressAtHrPanel", () => {
  beforeEach(() => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => payload,
    }) as unknown as typeof fetch;
  });

  it("viser ti års fremgang og felles segmenter", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ProgressAtHrPanel asOf="2027-01-02" />
      </QueryClientProvider>,
    );
    expect(await screen.findByRole("heading", { name: "Fremgang siste 10 år" })).toBeInTheDocument();
    expect(screen.getByText(/glidende snitt for siste 3 måneder/)).toBeInTheDocument();
    expect(screen.getByText("Motbakke – 268 m – 3,5 %")).toBeInTheDocument();
    expect(screen.getByText(/Samme segment 8,1 km\/t/)).toBeInTheDocument();
  });
});
