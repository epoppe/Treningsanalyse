import { fireEvent, render, screen } from "@testing-library/react";
import { NextWorkoutCard } from "@/components/cockpit/NextWorkoutCard";
import { PostSyncSummaryCard } from "@/components/cockpit/PostSyncSummaryCard";
import { WhyThisWorkout } from "@/components/cockpit/WhyThisWorkout";
import { WhatChangedCard } from "@/components/cockpit/WhatChangedCard";
import { ComparableSessionsCard } from "@/components/cockpit/ComparableSessionsCard";
import { PlanChangeTimeline } from "@/components/cockpit/PlanChangeTimeline";
import { PlanVsActualTable } from "@/components/cockpit/PlanVsActualTable";
import { MesocycleOverview } from "@/components/cockpit/MesocycleOverview";
import { SavedAnalysisViews } from "@/components/analysis/SavedAnalysisViews";
import type { TodayDashboardPayload } from "@/types/today";

jest.mock("@/hooks/useDashboard", () => ({
  useDecisionHistoricalSupport: jest.fn(() => ({
    data: undefined,
    isLoading: false,
    isError: false,
  })),
  useComparableSessions: jest.fn(() => ({
    data: undefined,
    isLoading: false,
    isError: false,
    refetch: jest.fn(),
  })),
}));

const thresholdPayload: TodayDashboardPayload = {
  as_of: "2026-08-22",
  recommendation: {
    decision_status: "recommend",
    workout_type: "threshold",
    prescription: {
      title: "3 x 10 min controlled threshold",
      total_duration_min: 58,
      main_set: {
        repetitions: 3,
        work_duration_min: 10,
        recovery_duration_min: 2,
        target_hr: [158, 164],
        target_pace: [335, 345],
        target_rpe: [7, 8],
      },
    },
    confidence: 0.74,
    evidence_strength: 0.68,
  },
  decision_explanation: {
    top_reasons: [
      { code: "QUALITY_SESSION_DUE", doc: "Spacing supports quality" },
      { code: "RECOVERY_LOW", doc: "Recovery supports training" },
    ],
    evidence_strength: 0.68,
    decision_confidence: 0.74,
  },
};

const abstainPayload: TodayDashboardPayload = {
  recommendation: {
    decision_status: "abstain",
    safe_alternatives: [
      { workout_type: "easy_run", rationale: "Trygg volumøkt" },
      { workout_type: "recovery_run", rationale: "Ekstra restitusjon" },
    ],
  },
};

describe("PostSyncSummaryCard", () => {
  it("shows base-data confidence note when metrics were skipped", () => {
    render(
      <PostSyncSummaryCard
        data={{
          activity_name: "Rolig tur",
          session_type: "easy_aerobic",
          session_quality: { label: "moderate", score: 62, confidence: 0.44 },
          metrics_confidence: "reduced",
          metrics_note:
            "Avledede metrikker ble hoppet over. Sammendrag og råd bruker ferske grunndata med lavere confidence.",
        }}
      />,
    );
    expect(screen.getByText(/Noen beregninger mangler/i)).toBeInTheDocument();
    expect(screen.queryByText(/44%|confidence/i)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Prøv på nytt/ })).toHaveAttribute("href", "/synkronisering");
  });
});

describe("NextWorkoutCard", () => {
  it("renders a normal threshold recommendation", () => {
    render(<NextWorkoutCard data={thresholdPayload} />);
    expect(screen.getByRole("heading", { name: "Kontrollert terskel" })).toBeInTheDocument();
    expect(screen.getByText(/3 × 10 min/)).toBeInTheDocument();
    expect(screen.queryByText(/74%/)).not.toBeInTheDocument();
    expect(screen.getByText(/158–164 slag\/min/i)).toBeInTheDocument();
    expect(screen.getByText(/5:35\/km–5:45\/km/i)).toBeInTheDocument();
    expect(screen.getByText(/Dagens anbefaling/)).toBeInTheDocument();
  });

  it("shows lowered confidence when derived metrics were skipped", () => {
    render(
      <NextWorkoutCard
        data={{
          ...thresholdPayload,
          recommendation: { ...thresholdPayload.recommendation, evidence_strength: 0.4 },
          decision_explanation: {
            advice: {
              assessment: "Forsiktig forslag",
              supporting: [],
              cautions: [],
              limitations: ["Avledede beregninger mangler."],
              adjustment: "Juster etter oppvarming.",
              confidence_reduced: true,
              since_yesterday: null,
            },
          },
        }}
      />,
    );
    expect(screen.getByText(/sikkerheten er redusert/i)).toBeInTheDocument();
  });

  it("renders abstain alternatives instead of a single prescription", () => {
    render(<NextWorkoutCard data={{
      ...abstainPayload,
      recommendation: {
        ...abstainPayload.recommendation,
        conditional_alternative: { workout_type: "easy_run", condition: "Passer hvis du vil bevege deg rolig." },
      },
      decision_explanation: { advice: { assessment: "Ingen entydig anbefaling", supporting: [], cautions: [], limitations: [], adjustment: "", confidence_reduced: true, since_yesterday: null } },
    }} />);
    expect(screen.getByText(/Ingen entydig anbefaling/i)).toBeInTheDocument();
    expect(screen.getByText(/Alternativ: Rolig løp/i)).toBeInTheDocument();
  });

  it("viser ikke forkastede kandidater som trygge alternativer", () => {
    render(<NextWorkoutCard data={{
      recommendation: { decision_status: "insufficient_data" },
      decision_explanation: { alternatives: [{ workout_type: "threshold", eligible: false }] },
    }} />);
    expect(screen.queryByText(/Kontrollert terskel/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Alternativ A/)).not.toBeInTheDocument();
  });

  it("gjeninnfører ikke utelatt tempo fra overordnet mål", () => {
    render(<NextWorkoutCard data={{
      recommendation: {
        decision_status: "weak_preference",
        workout_type: "easy_run",
        prescription: { main_set: { target_pace_sec_km: null, pace_omitted_reason: "threshold_confidence_low" } },
        workout: { duration_min: [40, 60], target_pace: [300, 320] },
        conditional_alternative: { workout_type: "recovery_run", condition: "Passer hvis kroppen kjennes tung." },
      },
    }} />);
    expect(screen.queryByText(/5:00\/km/)).not.toBeInTheDocument();
    expect(screen.getByText(/Styr etter opplevd anstrengelse/)).toBeInTheDocument();
    expect(screen.getByText(/40–60 min/)).toBeInTheDocument();
    expect(screen.getByText(/Alternativ: Restitusjonsløp/)).toBeInTheDocument();
  });

  it("utelater tempo og varighet på en hviledag", () => {
    render(<NextWorkoutCard data={{
      recommendation: { workout_type: "rest", workout: { duration_min: [0, 0] }, prescription: {} },
    }} />);
    expect(screen.getByText("Hvile")).toBeInTheDocument();
    expect(screen.queryByText(/tempomål|Totalt/)).not.toBeInTheDocument();
  });
});

describe("WhatChangedCard", () => {
  it("renders recommendation change summary", () => {
    render(
      <WhatChangedCard
        data={{
          material_changes: [
            {
              metric: "hrv_delta_pct",
              label: "HRV",
              before: 2,
              after: 6,
              direction: "improved",
            },
          ],
          recommendation_changed: true,
          before_recommendation: "easy_run",
          after_recommendation: "threshold",
          summary: "Anbefaling endret.",
        }}
      />,
    );
    expect(screen.getByText(/Hva endret seg/i)).toBeInTheDocument();
    expect(screen.getByText(/Rolig løp → Kontrollert terskel/i)).toBeInTheDocument();
  });
});

describe("WhyThisWorkout", () => {
  it("shows the full assessment without overlapping detail levels", () => {
    render(<WhyThisWorkout workoutType="threshold" explanation={{
      advice: {
        assessment: "Anbefalt økt",
        supporting: ["Det er gått nok tid siden siste registrerte harde økt."],
        cautions: ["Hvilepulsen er høyere enn vanlig."],
        limitations: ["Terskelmålingen mangler."],
        adjustment: "Juster etter oppvarming.",
        confidence_reduced: true,
        since_yesterday: null,
      },
    }} />);
    expect(screen.getByText("Hele vurderingen")).toBeVisible();
    expect(screen.getByText("Taler for")).toBeVisible();
    expect(screen.getByText("Taler imot")).toBeVisible();
    expect(screen.getByText("Usikkerhet")).toBeVisible();
    expect(screen.getByText(/ikke at du trenger hvile/)).toBeVisible();
    expect(screen.queryByRole("tab", { name: "Mer" })).not.toBeInTheDocument();
  });
});

describe("ComparableSessionsCard", () => {
  it("renders percentile vs comparable sessions", () => {
    render(
      <ComparableSessionsCard
        data={{
          status: "ok",
          comparable_count: 5,
          percentile_vs_comparable: 72,
          current_quality: { session_type: "threshold", quality_score: 81 },
          matches: [{ activity_id: "999", activity_name: "Terskel løp" }],
        }}
      />,
    );
    expect(screen.getByText(/Vs\. dine lignende økter/i)).toBeInTheDocument();
    expect(screen.getByText(/72%/)).toBeInTheDocument();
  });
});

jest.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("tab=utvikling&period=90d"),
  useRouter: () => ({ replace: jest.fn() }),
  usePathname: () => "/analyse",
}));

describe("SavedAnalysisViews", () => {
  it("renders save bookmark UI", () => {
    render(<SavedAnalysisViews />);
    expect(screen.getByText(/Lagrede analyser/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Lagre visning/i })).toBeInTheDocument();
  });
});

describe("Plan cockpit components", () => {
  it("renders plan change timeline with Norwegian reason", () => {
    render(
      <PlanChangeTimeline
        history={[
          {
            version: 2,
            created_at: "2026-08-20T10:00:00+00:00",
            reason: ["no_quality_conflict"],
            week_objective: "Bygg terskel",
          },
        ]}
      />,
    );
    expect(screen.getByText(/Bygg terskel/i)).toBeInTheDocument();
    expect(screen.getByText(/Ingen planendring nødvendig/i)).toBeInTheDocument();
  });

  it("renders plan vs actual table", () => {
    render(
      <PlanVsActualTable
        days={[
          {
            date: "2026-08-18",
            weekday: 0,
            planned_type: "threshold",
            actual_type: "threshold",
            execution_status: "followed",
          },
        ]}
      />,
    );
    expect(screen.getAllByText(/Kontrollert terskel/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/Fulgt/i)).toBeInTheDocument();
  });

  it("renders mesocycle overview", () => {
    render(
      <MesocycleOverview
        weeks={[
          {
            week: 1,
            phase: "build",
            target_volume: [220, 320],
            quality_sessions: 2,
            primary_stimulus: "threshold",
          },
        ]}
      />,
    );
    expect(screen.getByText(/Uke 1/i)).toBeInTheDocument();
    expect(screen.getByText(/Oppbygging/i)).toBeInTheDocument();
  });
});
