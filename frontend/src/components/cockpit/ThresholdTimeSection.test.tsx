import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { sessionClassificationApi } from "@/dashboard/sessionClassificationApi";
import { SessionClassificationReview } from "@/components/cockpit/SessionClassificationReview";
import { ThresholdTimeSection, formatDuration } from "@/components/cockpit/ThresholdTimeSection";
import type { SessionClassificationPayload } from "@/types/sessionClassification";
import type { ThresholdTimePayload } from "@/types/thresholdTime";

jest.mock("@/dashboard/sessionClassificationApi", () => ({
  sessionClassificationApi: {
    get: jest.fn(),
    save: jest.fn(),
    reset: jest.fn(),
  },
}));

const classificationApi = sessionClassificationApi as unknown as { get: jest.Mock };

const classification: SessionClassificationPayload = {
  activity_id: "42",
  automatic_session_type: "easy_aerobic",
  automatic_confidence: 0.7,
  classification_evidence: ["easy"],
  interval_structure_source: "NONE",
  interval_structure_quality: null,
  interval_intensity_class: null,
  detected_work_repeats: null,
  classifier_version: "session-type-v1",
  historical_thresholds_available: true,
  manual_session_type: null,
  review_status: "UNREVIEWED",
  reviewed_at: null,
  predicted_session_type_at_review: null,
  predicted_confidence_at_review: null,
  classifier_version_at_review: null,
  classification_source_at_review: null,
  effective_session_type: "easy_aerobic",
  session_types: ["easy_aerobic", "threshold"],
};

function payload(overrides: Partial<ThresholdTimePayload> = {}): ThresholdTimePayload {
  return {
    activity_id: "42",
    status: "OK",
    algorithm_version: "near-lt2-time-v1",
    method: "forward_hold_until_next_sample",
    method_text: "method",
    limitations: "limitations",
    activity_local_date: "2026-05-20",
    lt2_hr_bpm: 170,
    lt2_observed_date: "2026-05-01",
    lt2_age_days: 19,
    threshold_source: "garmin",
    near_lt2_lower_hr_bpm: 156.4,
    near_lt2_upper_hr_bpm: 170,
    display_lower_hr_bpm: 157,
    display_upper_hr_bpm: 170,
    near_lt2_min_pct: 92,
    near_lt2_max_pct: 100,
    below_near_lt2_seconds: 1200,
    near_lt2_time_seconds: 1458,
    above_lt2_time_seconds: 192,
    unknown_hr_seconds: 10,
    valid_hr_seconds: 2850,
    near_lt2_share_pct: 51.1,
    above_lt2_share_pct: 6.7,
    activity_duration_seconds: 2900,
    elapsed_time_seconds: 2900,
    data_gap_seconds: 0,
    hr_coverage_pct: 98.3,
    coverage_basis: "ACTIVITY_DURATION",
    quality: "GOOD",
    quality_flags: [],
    ...overrides,
  };
}

describe("ThresholdTimeSection", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    classificationApi.get.mockReset();
    global.fetch = jest.fn();
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  function mockPayload(body: ThresholdTimePayload, status = 200) {
    (global.fetch as jest.Mock).mockResolvedValue({
      ok: status >= 200 && status < 300,
      status,
      json: async () => body,
    });
  }

  it("formats minutes and seconds and shows integer heart-rate bounds", async () => {
    mockPayload(payload());
    render(<ThresholdTimeSection activityId="42" />);
    expect(await screen.findByText("Historisk terskelpuls: 170 bpm")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Tid nær terskelpuls/ })).toBeInTheDocument();
    expect(screen.getByText("Pulsområde: 157–170 bpm")).toBeInTheDocument();
    expect(screen.getByText("Registrert tid nær terskel: 24 min 18 sek")).toBeInTheDocument();
    expect(screen.getByText("Registrert tid over terskel: 3 min 12 sek")).toBeInTheDocument();
    expect(screen.getByText("Pulsdekning: 98 %")).toBeInTheDocument();
    expect(screen.getByText("Datagrunnlag: Godt")).toBeInTheDocument();
    expect(formatDuration(0)).toBe("0 sek");
    expect(formatDuration(18)).toBe("18 sek");
  });

  it("shows zero registered near-threshold time", async () => {
    mockPayload(payload({ near_lt2_time_seconds: 0, above_lt2_time_seconds: 0 }));
    render(<ThresholdTimeSection activityId="42" />);
    expect(await screen.findByText("Registrert tid nær terskel: 0 sek")).toBeInTheDocument();
  });

  it("explains missing time series without showing zero seconds", async () => {
    mockPayload(
      payload({
        status: "INSUFFICIENT_DATA",
        near_lt2_time_seconds: null,
        above_lt2_time_seconds: null,
        quality: "MISSING",
        quality_flags: ["MISSING_HR_TIMESERIES"],
      }),
    );
    render(<ThresholdTimeSection activityId="42" />);
    expect(
      await screen.findByText("Vi mangler pulsmålinger for denne aktiviteten, så tiden kan ikke beregnes."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Registrert tid nær terskel/)).not.toBeInTheDocument();
  });

  it("explains missing historical threshold heart rate", async () => {
    mockPayload(
      payload({
        status: "INSUFFICIENT_DATA",
        lt2_hr_bpm: null,
        display_lower_hr_bpm: null,
        display_upper_hr_bpm: null,
        near_lt2_time_seconds: null,
        quality: "MISSING",
        quality_flags: ["MISSING_HISTORICAL_LT2"],
      }),
    );
    render(<ThresholdTimeSection activityId="42" />);
    expect(
      await screen.findByText("Vi mangler en historisk terskelpuls for denne aktiviteten."),
    ).toBeInTheDocument();
  });

  it("warns when heart-rate coverage is limited", async () => {
    mockPayload(
      payload({
        quality: "LOW",
        hr_coverage_pct: 62,
        quality_flags: ["INSUFFICIENT_HR_COVERAGE"],
      }),
    );
    render(<ThresholdTimeSection activityId="42" />);
    expect(
      await screen.findByText("Begrenset pulsdekning kan ha ført til undervurdering av tiden i pulsområdet."),
    ).toBeInTheDocument();
    expect(screen.getByText("Datagrunnlag: Begrenset")).toBeInTheDocument();
  });

  it("shows an API error", async () => {
    (global.fetch as jest.Mock).mockResolvedValue({
      ok: false,
      status: 500,
      json: async () => ({ detail: "Kunne ikke beregne tid nær terskelpuls." }),
    });
    render(<ThresholdTimeSection activityId="42" />);
    expect(await screen.findByText("Kunne ikke beregne tid nær terskelpuls.")).toBeInTheDocument();
  });

  it("forklarer at tredemølle ikke klassifiseres automatisk", async () => {
    classificationApi.get.mockRejectedValue(new Error("activity is not a run"));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <SessionClassificationReview activityId="42" />
      </QueryClientProvider>,
    );
    expect(
      await screen.findByText("Øktklassifisering gjelder utendørs løping. Denne aktiviteten klassifiseres ikke automatisk."),
    ).toBeInTheDocument();
    expect(screen.queryByText("activity is not a run")).not.toBeInTheDocument();
  });

  it("keeps the existing session classification visible", async () => {
    classificationApi.get.mockResolvedValue(classification);
    mockPayload(payload());
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <SessionClassificationReview activityId="42" />
        <ThresholdTimeSection activityId="42" />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Automatisk vurdering: Rolig løping")).toBeInTheDocument();
    expect(await screen.findByText("Registrert tid nær terskel: 24 min 18 sek")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Bekreft klassifisering" })).toBeInTheDocument();
  });

  it("keeps the section readable on a narrow viewport", async () => {
    mockPayload(payload());
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
    render(<ThresholdTimeSection activityId="42" />);
    expect(await screen.findByText("Pulsområde: 157–170 bpm")).toBeVisible();
    expect(screen.getByRole("heading", { name: /Tid nær terskelpuls/ }).closest("section")).toHaveClass("px-3");
  });
});
