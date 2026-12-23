import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { sessionClassificationApi } from "@/dashboard/sessionClassificationApi";
import { IntervalWorkSummary, formatClock, paceLabel, speedKmh } from "@/components/cockpit/IntervalWorkSummary";
import { SessionClassificationReview } from "@/components/cockpit/SessionClassificationReview";
import type { IntervalWorkSummary as Summary, SessionClassificationPayload } from "@/types/sessionClassification";

jest.mock("@/dashboard/sessionClassificationApi", () => ({
  sessionClassificationApi: {
    get: jest.fn(),
    save: jest.fn(),
    reset: jest.fn(),
  },
}));

const api = sessionClassificationApi as unknown as {
  get: jest.Mock;
  save: jest.Mock;
  reset: jest.Mock;
};

function bout(index: number, overrides: Partial<Summary["work_bouts"][number]> = {}) {
  return {
    work_bout_index: index,
    duration_seconds: 240,
    average_hr_bpm: 176,
    average_speed_mps: 4.111,
    hr_relative_to_lt2_pct: 103.5,
    hr_data_coverage_pct: 99,
    ...overrides,
  };
}

function summary(overrides: Partial<Summary> = {}): Summary {
  return {
    detected_work_repeats: 4,
    valid_work_bout_count: 4,
    valid_hr_work_bout_count: 4,
    work_duration_seconds: 962,
    partial_work_duration_seconds: null,
    work_duration_complete: true,
    work_duration_quality: "COMPLETE",
    work_duration_flags: [],
    mean_work_bout_duration_seconds: 240.5,
    shortest_work_bout_seconds: 240,
    longest_work_bout_seconds: 241,
    high_intensity_work_duration_seconds: 962,
    valid_hr_work_duration_seconds: 950,
    work_hr_coverage_pct: 99,
    weighted_mean_work_hr_bpm: 176.2,
    median_work_hr_bpm: 176,
    median_work_hr_relative_to_lt2_pct: 103.5,
    work_bouts_above_lt2: 3,
    work_bouts_above_lt2_pct: 75,
    interval_intensity_class: "HIGH_INTENSITY",
    interval_intensity_quality: "STRONG",
    interval_intensity_flags: [],
    interval_structure_quality: "STRONG",
    interval_structure_source: "ACTIVITY_LAPS",
    work_bouts: [bout(1), bout(2, { duration_seconds: 241, average_hr_bpm: 168, hr_relative_to_lt2_pct: 98.8 }), bout(3), bout(4)],
    ...overrides,
  };
}

const classification: SessionClassificationPayload = {
  activity_id: "42",
  automatic_session_type: "vo2_intervals",
  automatic_confidence: 0.8,
  classification_evidence: ["intervals"],
  interval_structure_source: "ACTIVITY_LAPS",
  interval_structure_quality: "STRONG",
  interval_intensity_class: "HIGH_INTENSITY",
  detected_work_repeats: 4,
  classifier_version: "session-type-v1",
  historical_thresholds_available: true,
  manual_session_type: null,
  review_status: "UNREVIEWED",
  reviewed_at: null,
  predicted_session_type_at_review: null,
  predicted_confidence_at_review: null,
  classifier_version_at_review: null,
  classification_source_at_review: null,
  effective_session_type: "vo2_intervals",
  session_types: ["threshold", "vo2_intervals"],
  interval_work_summary: summary(),
};

describe("IntervalWorkSummary", () => {
  it("shows high-intensity interval work", () => {
    render(<IntervalWorkSummary summary={summary()} />);
    expect(screen.getByRole("heading", { name: "Arbeidsdrag og intensitet" })).toBeInTheDocument();
    expect(screen.getByText("4 arbeidsdrag")).toBeInTheDocument();
    expect(screen.getByText("16 min 2 sek samlet arbeidstid")).toBeInTheDocument();
    expect(screen.getByText("4 min 1 sek gjennomsnittlig drag")).toBeInTheDocument();
    expect(screen.getByText("176 bpm gjennomsnittspuls")).toBeInTheDocument();
    expect(screen.getByText("3 av 4 drag over terskelpuls")).toBeInTheDocument();
    expect(screen.getByText("99 % pulsdekning")).toBeInTheDocument();
    expect(screen.getByText("Intensitetsklassifisering: Høy intensitet")).toBeInTheDocument();
    expect(screen.getByText("Datakilde: Rundedata")).toBeInTheDocument();
    expect(screen.getByText(/Høy intensitet betyr at arbeidsdragene samlet/)).toBeInTheDocument();
    expect(screen.queryByText(/VO2max/)).not.toBeInTheDocument();
  });

  it("shows threshold intervals without high-intensity work time", () => {
    render(
      <IntervalWorkSummary
        summary={summary({
          interval_intensity_class: "THRESHOLD_LIKE",
          high_intensity_work_duration_seconds: null,
          work_bouts_above_lt2: 0,
          weighted_mean_work_hr_bpm: 164,
        })}
      />,
    );
    expect(screen.getByText("Intensitetsklassifisering: Terskelliknende")).toBeInTheDocument();
    expect(screen.getByText("16 min 2 sek samlet arbeidstid")).toBeInTheDocument();
    expect(screen.queryByText(/Høyintensiv arbeidstid/)).not.toBeInTheDocument();
    expect(screen.getByText("0 av 4 drag over terskelpuls")).toBeInTheDocument();
  });

  it("does not treat missing heart rate as a bout under LT2", () => {
    render(
      <IntervalWorkSummary
        summary={summary({
          valid_hr_work_bout_count: 0,
          work_bouts_above_lt2: null,
          weighted_mean_work_hr_bpm: null,
          work_hr_coverage_pct: 0,
          interval_intensity_class: "UNKNOWN",
          high_intensity_work_duration_seconds: null,
          work_bouts: [bout(1, { average_hr_bpm: null, hr_relative_to_lt2_pct: null, hr_data_coverage_pct: 0 })],
          valid_work_bout_count: 1,
        })}
      />,
    );
    expect(screen.getByText("16 min 2 sek samlet arbeidstid")).toBeInTheDocument();
    expect(screen.getByText("Pulsgrunnlag mangler for å telle drag over terskelpuls")).toBeInTheDocument();
    expect(screen.queryByText(/av 0 drag/)).not.toBeInTheDocument();
    expect(screen.queryByText(/under LT2/)).not.toBeInTheDocument();
  });

  it("shows partial duration without presenting it as complete", () => {
    render(
      <IntervalWorkSummary
        summary={summary({
          work_duration_seconds: null,
          partial_work_duration_seconds: 720,
          work_duration_complete: false,
          work_duration_quality: "PARTIAL",
          work_duration_flags: ["INCOMPLETE_WORK_BOUT_DURATION"],
          high_intensity_work_duration_seconds: null,
          mean_work_bout_duration_seconds: 240,
        })}
      />,
    );
    expect(screen.getByText("Delvis registrert arbeidstid: 12 min 0 sek")).toBeInTheDocument();
    expect(screen.queryByText(/samlet arbeidstid/)).not.toBeInTheDocument();
    expect(screen.getByText(/Manglende drag er ikke fylt inn/)).toBeInTheDocument();
  });

  it("does not show missing structure as zero minutes", () => {
    render(
      <IntervalWorkSummary
        summary={summary({
          valid_work_bout_count: 0,
          work_duration_seconds: null,
          work_duration_complete: false,
          work_duration_quality: "UNAVAILABLE",
          work_duration_flags: ["NO_IDENTIFIED_WORK_BOUTS", "INSUFFICIENT_INTERVAL_STRUCTURE"],
          mean_work_bout_duration_seconds: null,
          high_intensity_work_duration_seconds: null,
          work_bouts: [],
          interval_intensity_class: "UNKNOWN",
        })}
      />,
    );
    expect(screen.getByText("Ingen identifiserte arbeidsdrag")).toBeInTheDocument();
    expect(screen.queryByText(/0 sek samlet/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Pulsgrunnlag mangler/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Vis arbeidsdrag" })).not.toBeInTheDocument();
  });

  it("formats duration, speed, pace and LT2 share", () => {
    expect(formatClock(240)).toBe("4:00");
    expect(formatClock(241)).toBe("4:01");
    expect(speedKmh(4.111)).toBeCloseTo(14.7996);
    expect(paceLabel(4.111)).toBe("4:03");
    render(<IntervalWorkSummary summary={summary()} />);
    fireEvent.click(screen.getByRole("button", { name: "Vis arbeidsdrag" }));
    expect(screen.getAllByText("4:00").length).toBeGreaterThan(0);
    expect(screen.getAllByText("14,8").length).toBeGreaterThan(0);
    expect(screen.getAllByText("4:03").length).toBeGreaterThan(0);
    expect(screen.getAllByText("104 %").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Skjul arbeidsdrag" }));
    expect(screen.queryByRole("columnheader", { name: "Drag" })).not.toBeInTheDocument();
  });

  it("keeps missing speed and heart rate readable", () => {
    render(
      <IntervalWorkSummary
        summary={summary({
          work_bouts: [bout(1, { average_speed_mps: null, average_hr_bpm: null, hr_relative_to_lt2_pct: null })],
        })}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Vis arbeidsdrag" }));
    expect(screen.getAllByText("Ikke tilgjengelig").length).toBeGreaterThan(0);
  });
});

describe("SessionClassificationReview work summary", () => {
  beforeEach(() => {
    api.get.mockReset();
    api.save.mockReset();
    api.reset.mockReset();
  });

  it("keeps older classification payloads without a work summary", async () => {
    const { interval_work_summary: _ignored, ...older } = classification;
    api.get.mockResolvedValue(older);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <SessionClassificationReview activityId="42" />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Automatisk vurdering: VO2-intervaller")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Arbeidsdrag og intensitet" })).not.toBeInTheDocument();
  });

  it("keeps measured work time after a manual correction and does not refetch for the table", async () => {
    api.get.mockResolvedValue(classification);
    api.save.mockResolvedValue({
      ...classification,
      manual_session_type: "threshold",
      review_status: "CORRECTED",
      effective_session_type: "threshold",
      predicted_session_type_at_review: "vo2_intervals",
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <SessionClassificationReview activityId="42" />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("16 min 2 sek samlet arbeidstid")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Vis arbeidsdrag" }));
    expect(api.get).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Endre økttype" }));
    fireEvent.change(screen.getByLabelText("Økttype"), { target: { value: "threshold" } });
    fireEvent.click(screen.getByRole("button", { name: "Lagre økttype" }));
    expect(await screen.findByText("Din vurdering: Terskeltrening")).toBeInTheDocument();
    expect(screen.getByText("16 min 2 sek samlet arbeidstid")).toBeInTheDocument();
    expect(api.get).toHaveBeenCalledTimes(1);
    expect(api.save).toHaveBeenCalledTimes(1);
  });
});
