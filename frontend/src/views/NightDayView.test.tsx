import { fireEvent, render, screen } from "@testing-library/react";
import NightDayView from "./NightDayView";
import type { TimelineResponse } from "@/lib/nightDay";

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverStub }).ResizeObserver = ResizeObserverStub;

const push = jest.fn();
const replace = jest.fn();
let search = "visning=natt&date=2026-11-29";
const timeline = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  useSearchParams: () => new URLSearchParams(search),
}));

jest.mock("@/hooks/useHealthTimeline", () => ({
  useHealthTimeline: (...args: unknown[]) => timeline(...args),
}));

jest.mock("@/components/quality/AnalysisBasisPanel", () => ({
  AnalysisBasisPanel: () => null,
}));

jest.mock("@/components/garmin/SleepExtrasPanel", () => ({
  SleepExtrasPanel: () => null,
}));

function payload(overrides: Partial<TimelineResponse> = {}): TimelineResponse {
  return {
    mode: "night",
    date: "2026-11-29",
    date_meaning: "oppvakningsdato",
    timezone: "Europe/Oslo",
    timezone_assumption: true,
    window: {
      start_utc: "2026-11-28T20:57:00Z",
      end_utc: "2026-11-29T05:52:00Z",
      start_local: "2026-11-28T21:57:00+01:00",
      end_local: "2026-11-29T06:52:00+01:00",
      duration_seconds: 32100,
      basis: "sleep_timeline",
    },
    sleep: {
      sleep_seconds: null,
      sleep_score: null,
      awake_seconds: null,
      garmin_wake_episodes: null,
      derived_awake_period_count: 0,
      derived_awake_basis: "Sammenslåtte intervaller som Garmin har klassifisert som AWAKE.",
      aggregate_status: "not_synced",
    },
    tracks: [
      {
        id: "sleep_stages",
        source: "garmin_health_timeseries.sleep_timeline",
        unit: "stage",
        kind: "interval",
        status: "available",
        valid_count: 1,
        aggregated: false,
        summary: { interval_count: 1 },
        points: [],
        intervals: [{ start: Date.parse("2026-11-28T20:57:00Z"), end: Date.parse("2026-11-28T21:10:00Z"), stage: "LIGHT" }],
        limitations: [],
      },
      {
        id: "heart_rate",
        source: "garmin_health_timeseries.heart_rate_day",
        unit: "bpm",
        kind: "point",
        status: "partial",
        valid_count: 2,
        aggregated: false,
        summary: { count: 2, min: 0, max: 60 },
        points: [
          { t: Date.parse("2026-11-28T23:00:00Z"), v: 0 },
          { t: Date.parse("2026-11-29T02:00:00Z"), v: 60 },
        ],
        intervals: [],
        gap_ms: 15 * 60 * 1000,
        limitations: ["Serien dekker bare en del av det valgte tidsrommet."],
      },
      {
        id: "hrv",
        source: "garmin_health_timeseries.hrv_night",
        unit: "ms",
        kind: "point",
        status: "read_error",
        valid_count: 0,
        aggregated: false,
        summary: null,
        points: [],
        intervals: [],
        limitations: ["Lokal lesing feilet for dette sporet."],
      },
    ],
    limitations: ["Søvnstadier og våkenperioder er klokkeestimater, ikke en medisinsk søvnmåling."],
    repair: {
      start_date: "2026-11-27",
      end_date: "2026-11-30",
      href: "/data/kvalitet?start_date=2026-11-27&end_date=2026-11-30",
    },
    ...overrides,
  };
}

describe("NightDayView", () => {
  beforeEach(() => {
    push.mockReset();
    replace.mockReset();
    timeline.mockReset();
    search = "visning=natt&date=2026-11-29";
    timeline.mockReturnValue({ data: payload(), isLoading: false, isError: false });
  });

  it("viser valgt natt fra direkte lenke og skiller manglende verdier fra null", () => {
    render(<NightDayView mode="night" />);
    expect(screen.getByText(/Oppvåkningsdato 2026-11-29/)).toBeInTheDocument();
    expect(screen.getByText("Søvntid: Mangler")).toBeInTheDocument();
    expect(screen.getByText("Garmins antall oppvåkninger: Mangler")).toBeInTheDocument();
    expect(screen.getByText("Avledede våkenperioder: 0")).toBeInTheDocument();
    expect(screen.getByText(/laveste 0/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Etterfyll manglende data/ })).toHaveAttribute(
      "href",
      "/data/kvalitet?start_date=2026-11-27&end_date=2026-11-30",
    );
  });

  it("lar et feilet spor stå uten å skjule de andre", () => {
    render(<NightDayView mode="night" />);
    expect(screen.getByText("Noen spor kunne ikke leses. De andre vises likevel.")).toBeInTheDocument();
    expect(screen.getByText("Søvnforløp")).toBeInTheDocument();
    expect(screen.getByText("Puls")).toBeInTheDocument();
  });

  it("henter valgfrie spor først når de åpnes", () => {
    render(<NightDayView mode="night" />);
    expect(timeline).toHaveBeenCalledWith("night", "2026-11-29", "", ["sleep_stages", "heart_rate", "hrv"]);
    fireEvent.click(screen.getByLabelText("Respirasjon"));
    expect(push).toHaveBeenCalledWith(expect.stringContaining("spor=respiration"));
  });

  it("ignorerer svar for en annen dato", () => {
    timeline.mockReturnValue({ data: payload({ date: "2026-11-28" }), isLoading: false, isError: false });
    render(<NightDayView mode="night" />);
    expect(screen.queryByText(/Oppvåkningsdato 2026-11-28/)).not.toBeInTheDocument();
    expect(screen.queryByText("Søvnforløp")).not.toBeInTheDocument();
  });

  it("flytter markøren med tastatur og viser faktisk måletid", () => {
    render(<NightDayView mode="night" />);
    const chart = screen.getByRole("application", { name: "Puls tidsgraf" });
    chart.focus();
    fireEvent.keyDown(chart, { key: "Home" });
    expect(screen.getByText(/Markør/)).toBeInTheDocument();
    fireEvent.change(screen.getAllByLabelText("Tidspunkt")[0], {
      target: { value: String(Date.parse("2026-11-28T23:00:00Z")) },
    });
    expect(screen.getByText(/0 slag\/min kl\./)).toBeInTheDocument();
  });
});
