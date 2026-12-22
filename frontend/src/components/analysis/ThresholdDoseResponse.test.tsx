import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ThresholdDoseResponseGroup, ThresholdDoseResponsePayload } from "@/types/analysis";
import ThresholdDoseResponse from "./ThresholdDoseResponse";

function group(
  overrides: Partial<ThresholdDoseResponseGroup> & Pick<ThresholdDoseResponseGroup, "group_id">,
): ThresholdDoseResponseGroup {
  return {
    min_session_count: 0,
    max_session_count: 0,
    block_count: 3,
    median_threshold_session_count: 0,
    median_threshold_sessions_per_week: 0,
    median_weekly_tss: 210,
    median_speed_change_pct: 0.3,
    mean_speed_change_pct: 0.2,
    q1_speed_change_pct: 0.1,
    q3_speed_change_pct: 0.5,
    min_speed_change_pct: -0.2,
    max_speed_change_pct: 0.8,
    improved_block_count: 2,
    unchanged_block_count: 1,
    declined_block_count: 0,
    improvement_rate_pct: 66.7,
    median_classification_coverage_pct: 100,
    fully_classified_block_count: 3,
    partially_classified_block_count: 0,
    unknown_running_activity_count: 0,
    block_ids: ["a", "b", "c"],
    data_quality: "LIMITED",
    quality_flags: ["LIMITED"],
    leave_one_out_median_min_pct: 0.2,
    leave_one_out_median_max_pct: 0.4,
    median_direction_stable: true,
    ...overrides,
  };
}

function dose(overrides: Partial<ThresholdDoseResponsePayload> = {}): ThresholdDoseResponsePayload {
  return {
    status: "COMPARABLE_GROUPS",
    method: "test",
    exposure_unit: "threshold_sessions_per_28_days",
    valid_block_count: 8,
    minimum_comparison_group_size: 3,
    populated_group_count: 3,
    comparable_group_count: 2,
    groups: [
      group({ group_id: "ZERO" }),
      group({
        group_id: "ONE_TO_TWO",
        min_session_count: 1,
        max_session_count: 2,
        block_count: 2,
        median_weekly_tss: 1250,
        median_speed_change_pct: 0.8,
        improved_block_count: 1,
        data_quality: "VERY_LIMITED",
        quality_flags: ["VERY_LIMITED"],
        leave_one_out_median_min_pct: null,
        leave_one_out_median_max_pct: null,
        median_direction_stable: null,
      }),
      group({
        group_id: "THREE_TO_FOUR",
        min_session_count: 3,
        max_session_count: 4,
        block_count: 0,
        median_weekly_tss: null,
        median_speed_change_pct: null,
        improvement_rate_pct: null,
        data_quality: "NO_DATA",
        quality_flags: [],
        improved_block_count: 0,
      }),
      group({
        group_id: "FIVE_TO_SIX",
        min_session_count: 5,
        max_session_count: 6,
        median_weekly_tss: 310,
        median_speed_change_pct: 2.5,
        improved_block_count: 3,
        block_count: 4,
        data_quality: "LIMITED",
      }),
      group({ group_id: "SEVEN_TO_EIGHT", block_count: 0, data_quality: "NO_DATA", median_speed_change_pct: null, median_weekly_tss: null }),
      group({ group_id: "NINE_OR_MORE", block_count: 0, data_quality: "NO_DATA", median_speed_change_pct: null, median_weekly_tss: null }),
    ],
    comparisons: [{
      from_group: "ZERO",
      to_group: "ONE_TO_TWO",
      median_session_count_difference: 1,
      median_speed_change_difference_pp: 0.5,
      median_weekly_tss_difference: 25,
      comparison_available: true,
      quality_flags: [],
    }],
    quality_flags: ["LIMITED", "VERY_LIMITED"],
    quality_reasons: [],
    limitations: "test",
    ...overrides,
  };
}

it("viser frekvensgrupper og skjuler tomme grupper", () => {
  render(<ThresholdDoseResponse doseResponse={dose()} />);
  expect(screen.getByText("Fremgang ved ulik terskelfrekvens")).toBeInTheDocument();
  expect(screen.getByText("Ingen identifiserte terskeløkter")).toBeInTheDocument();
  expect(screen.getByText("1–2 økter")).toBeInTheDocument();
  expect(screen.getByText("5–6 økter")).toBeInTheDocument();
  expect(screen.queryByText("3–4 økter")).not.toBeInTheDocument();
  expect(screen.queryByText("7–8 økter")).not.toBeInTheDocument();
  expect(screen.getAllByText("Svært begrenset grunnlag").length).toBeGreaterThan(0);
  expect(screen.getByText("+0,30 %")).toBeInTheDocument();
  expect(screen.getByText("+2,50 %")).toBeInTheDocument();
  expect(screen.getByText("1 250")).toBeInTheDocument();
  expect(screen.getByText("2 av 3")).toBeInTheDocument();
  expect(screen.queryByText(/anbefalt/i)).not.toBeInTheDocument();
  expect(screen.queryByText(/optimal/i)).not.toBeInTheDocument();
});

it("viser advarsel om uklassifiserte aktiviteter og samvariasjon med TSS", () => {
  render(
    <ThresholdDoseResponse
      doseResponse={dose({
        quality_flags: ["ZERO_THRESHOLD_WITH_UNKNOWN_ACTIVITIES", "HIGH_LOAD_CONFOUNDING_RISK"],
      })}
      loadConfounding={{
        status: "VALID",
        spearman_rho: 0.82,
        quality_reasons: [],
        high_load_confounding_risk: true,
      }}
    />,
  );
  expect(screen.getAllByText(/mangler klassifisering/).length).toBeGreaterThan(0);
  expect(screen.getByText(/Perioder med flere terskeløkter hadde også høyere samlet treningsbelastning/)).toBeInTheDocument();
});

it("viser manglende gruppeforskjeller og sensitivitet", () => {
  render(<ThresholdDoseResponse doseResponse={dose({ status: "DESCRIPTIVE_ONLY", comparisons: [] })} />);
  expect(screen.getByText("Ingen tilgjengelige gruppeforskjeller.")).toBeInTheDocument();
  expect(screen.getByText(/få sammenlignbare perioder/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Vis spredning og sensitivitet" }));
  expect(screen.getAllByText(/Median når én periode fjernes/).length).toBeGreaterThan(0);
  expect(screen.getByText(/ikke et statistisk konfidensintervall/)).toBeInTheDocument();
});

it("tåler manglende dose_response i eldre API-respons", () => {
  render(<ThresholdDoseResponse doseResponse={null} />);
  expect(screen.getByText(/Grupperingen av terskelfrekvens finnes ikke i denne analyseresponsen/)).toBeInTheDocument();
  expect(screen.getByText("Historisk underbygde øktfrekvenser")).toBeInTheDocument();
  expect(screen.getByText(/Vurderingen av historisk underbygde øktfrekvenser finnes ikke/)).toBeInTheDocument();
});

it("viser gjentatt historisk fremgang bare for kvalifisert frekvensgruppe", () => {
  render(
    <ThresholdDoseResponse
      doseResponse={dose()}
      individualFrequencyRanges={{
        status: "VALID",
        exposure_unit: "threshold_sessions_per_28_days",
        analysis_period: { start: "2024-01-01", end: "2025-12-31" },
        split_date: "2024-12-31",
        valid_block_count: 4,
        fully_classified_block_count: 4,
        excluded_block_count: 0,
        exclusion_counts: {},
        qualified_range_count: 1,
        qualified_range_ids: ["THREE_TO_FOUR"],
        quality_reasons: [],
        quality_flags: ["HIGH_LOAD_CONFOUNDING_RISK"],
        method: "test",
        limitations: "test",
        groups: [
          {
            group_id: "THREE_TO_FOUR",
            status: "REPEATED_POSITIVE_HISTORY",
            original_block_count: 4,
            qualified_input_block_count: 4,
            observed_min_session_count: 3,
            observed_max_session_count: 4,
            median_session_count: 3.5,
            median_sessions_per_week: 0.875,
            median_weekly_tss: 210,
            median_speed_change_pct: 1.0,
            leave_one_out_median_min_pct: 0.8,
            early_period_summary: {
              block_count: 2,
              observed_min_session_count: 3,
              observed_max_session_count: 4,
              median_session_count: 3.5,
              median_weekly_tss: 200,
              median_speed_change_pct: 1.1,
              improved_block_count: 2,
              unchanged_block_count: 0,
              declined_block_count: 0,
              first_load_date: "2024-03-01",
              last_load_date: "2024-06-28",
            },
            late_period_summary: {
              block_count: 2,
              observed_min_session_count: 3,
              observed_max_session_count: 4,
              median_session_count: 3.5,
              median_weekly_tss: 220,
              median_speed_change_pct: 0.9,
              improved_block_count: 2,
              unchanged_block_count: 0,
              declined_block_count: 0,
              first_load_date: "2025-03-01",
              last_load_date: "2025-06-28",
            },
            quality_reasons: [],
            quality_flags: ["HIGH_LOAD_CONFOUNDING_RISK"],
          },
        ],
      }}
    />,
  );
  expect(screen.getByText("Historisk underbygde øktfrekvenser")).toBeInTheDocument();
  expect(screen.getByText(/Status: Gjentatt historisk fremgang/)).toBeInTheDocument();
  expect(screen.getAllByText(/3–4 økter per fire uker/).length).toBeGreaterThan(0);
  expect(screen.getAllByText(/Sterk samvariasjon med samlet treningsbelastning/).length).toBeGreaterThan(0);
  expect(screen.queryByText(/anbefalt/i)).not.toBeInTheDocument();
});
