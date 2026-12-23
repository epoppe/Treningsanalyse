import type { ReactElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { sessionClassificationApi } from "@/dashboard/sessionClassificationApi";
import { SessionClassificationReview } from "@/components/cockpit/SessionClassificationReview";
import { SessionFeelFeedback } from "@/components/cockpit/SessionFeelFeedback";
import { coachingEvidenceApi } from "@/dashboard/coachingEvidenceApi";
import type { SessionClassificationPayload } from "@/types/sessionClassification";

jest.mock("@/dashboard/sessionClassificationApi", () => ({
  sessionClassificationApi: {
    get: jest.fn(),
    save: jest.fn(),
    reset: jest.fn(),
  },
}));

jest.mock("@/dashboard/coachingEvidenceApi", () => ({
  coachingEvidenceApi: {
    feedback: jest.fn(),
    prompt: jest.fn(),
    saveFeedback: jest.fn(),
  },
}));

const api = sessionClassificationApi as unknown as {
  get: jest.Mock;
  save: jest.Mock;
  reset: jest.Mock;
};

const feedbackApi = coachingEvidenceApi as unknown as {
  feedback: jest.Mock;
  prompt: jest.Mock;
  saveFeedback: jest.Mock;
};

const base: SessionClassificationPayload = {
  activity_id: "42",
  automatic_session_type: "threshold",
  automatic_confidence: 0.84,
  classification_evidence: ["62% between LT1 and LT2"],
  interval_structure_source: "ACTIVITY_LAPS",
  interval_structure_quality: "UNKNOWN",
  interval_intensity_class: null,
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
  effective_session_type: "threshold",
  session_types: [
    "recovery_run",
    "easy_aerobic",
    "long_aerobic",
    "steady",
    "tempo",
    "threshold",
    "vo2_intervals",
    "anaerobic",
    "race",
    "mixed",
  ],
};

function renderReview(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("SessionClassificationReview", () => {
  beforeEach(() => {
    api.get.mockReset();
    api.save.mockReset();
    api.reset.mockReset();
    feedbackApi.feedback.mockReset();
    feedbackApi.prompt.mockReset();
    feedbackApi.saveFeedback.mockReset();
  });

  it("shows the automatic classification and score", async () => {
    api.get.mockResolvedValue(base);
    renderReview(<SessionClassificationReview activityId="42" />);
    expect(await screen.findByText("Automatisk vurdering: Terskeltrening")).toBeInTheDocument();
    expect(screen.getByText(/Klassifiseringsscore: 0,84/)).toBeInTheDocument();
    expect(screen.getByText("Datakilde: Rundedata")).toBeInTheDocument();
    expect(screen.getByText("Arbeidsdrag: 4")).toBeInTheDocument();
    expect(screen.getByText(/ikke en kalibrert sannsynlighet/)).toBeInTheDocument();
  });

  it("confirms the shown classification", async () => {
    api.get.mockResolvedValue(base);
    api.save.mockResolvedValue({
      ...base,
      manual_session_type: "threshold",
      review_status: "CONFIRMED",
      predicted_session_type_at_review: "threshold",
      effective_session_type: "threshold",
    });
    renderReview(<SessionClassificationReview activityId="42" />);
    fireEvent.click(await screen.findByRole("button", { name: "Bekreft klassifisering" }));
    expect(await screen.findByText("Status: Bekreftet av deg")).toBeInTheDocument();
    expect(screen.getByText("Vurderingen er lagret.")).toBeInTheDocument();
    expect(api.save).toHaveBeenCalledWith(
      "42",
      expect.objectContaining({
        decision: "confirm",
        expected_automatic_session_type: "threshold",
        expected_classifier_version: "session-type-v1",
      }),
    );
  });

  it("corrects the session type", async () => {
    api.get.mockResolvedValue({ ...base, automatic_session_type: "vo2_intervals" });
    api.save.mockResolvedValue({
      ...base,
      automatic_session_type: "vo2_intervals",
      manual_session_type: "threshold",
      review_status: "CORRECTED",
      predicted_session_type_at_review: "vo2_intervals",
      effective_session_type: "threshold",
    });
    renderReview(<SessionClassificationReview activityId="42" />);
    fireEvent.click(await screen.findByRole("button", { name: "Endre økttype" }));
    fireEvent.change(screen.getByLabelText("Økttype"), { target: { value: "threshold" } });
    fireEvent.click(screen.getByRole("button", { name: "Lagre økttype" }));
    expect(await screen.findByText("Din vurdering: Terskeltrening")).toBeInTheDocument();
    expect(screen.getByText("Automatisk vurdering: VO2-intervaller")).toBeInTheDocument();
    expect(screen.getAllByText("Automatisk vurdering: VO2-intervaller")).toHaveLength(1);
    expect(screen.getByText("Status: Korrigert manuelt")).toBeInTheDocument();
  });

  it("resets a saved review", async () => {
    api.get.mockResolvedValue({
      ...base,
      manual_session_type: "tempo",
      review_status: "CORRECTED",
      predicted_session_type_at_review: "threshold",
    });
    api.reset.mockResolvedValue(base);
    renderReview(<SessionClassificationReview activityId="42" />);
    fireEvent.click(await screen.findByRole("button", { name: "Tilbakestill" }));
    await waitFor(() => expect(screen.queryByText("Status: Korrigert manuelt")).not.toBeInTheDocument());
    expect(screen.getByText("Vurderingen er tilbakestilt.")).toBeInTheDocument();
  });

  it("explains a missing automatic classification and hides a missing score", async () => {
    api.get.mockResolvedValue({
      ...base,
      automatic_session_type: "unknown",
      automatic_confidence: null,
      classification_evidence: ["missing_historical_thresholds"],
      detected_work_repeats: null,
      historical_thresholds_available: false,
      effective_session_type: "unknown",
    });
    renderReview(<SessionClassificationReview activityId="42" />);
    expect(
      await screen.findByText(
        "Appen har ikke tilstrekkelig grunnlag til å klassifisere økten. Du kan registrere økttypen manuelt.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Klassifiseringsscore/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bekreft klassifisering" })).not.toBeInTheDocument();
  });

  it("shows a saved review after reload", async () => {
    api.get.mockResolvedValue({
      ...base,
      manual_session_type: "tempo",
      review_status: "CORRECTED",
      predicted_session_type_at_review: "threshold",
      effective_session_type: "tempo",
    });
    const view = renderReview(<SessionClassificationReview activityId="42" />);
    expect(await screen.findByText("Din vurdering: Tempoløping")).toBeInTheDocument();
    view.unmount();
    renderReview(<SessionClassificationReview activityId="42" />);
    expect(await screen.findByText("Status: Korrigert manuelt")).toBeInTheDocument();
  });

  it("shows a save error", async () => {
    api.get.mockResolvedValue(base);
    api.save.mockRejectedValue(new Error("Kunne ikke lagre vurderingen (500)."));
    renderReview(<SessionClassificationReview activityId="42" />);
    fireEvent.click(await screen.findByRole("button", { name: "Bekreft klassifisering" }));
    expect(await screen.findByText("Kunne ikke lagre vurderingen (500).")).toBeInTheDocument();
  });

  it("does not clear unsaved ordinary feedback", async () => {
    api.get.mockResolvedValue(base);
    api.save.mockResolvedValue({
      ...base,
      manual_session_type: "threshold",
      review_status: "CONFIRMED",
    });
    feedbackApi.feedback.mockResolvedValue({
      status: "ok",
      activity_id: "42",
      feedback: null,
      quick_feel: [{ value: "easy", label: "Lettere enn forventet" }],
      rpe: { min: 1, max: 10 },
      pain: { min: 0, max: 10 },
      motivation: { min: 1, max: 5 },
      legs: ["fresh", "normal", "heavy"],
    });
    feedbackApi.prompt.mockResolvedValue({
      status: "ok",
      should_prompt: false,
      already_has_feedback: false,
      priority: "none",
      reasons: [],
      activity_id: "42",
    });
    renderReview(
      <>
        <SessionClassificationReview activityId="42" />
        <SessionFeelFeedback activityId="42" />
      </>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Mer" }));
    fireEvent.change(screen.getByLabelText(/RPE/), { target: { value: "6" } });
    fireEvent.click(screen.getByRole("button", { name: "Bekreft klassifisering" }));
    expect(await screen.findByText("Vurderingen er lagret.")).toBeInTheDocument();
    expect(screen.getByLabelText(/RPE/)).toHaveValue("6");
    expect(feedbackApi.saveFeedback).not.toHaveBeenCalled();
  });
});
