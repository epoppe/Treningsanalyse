import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type { Vo2DoseResponseGroup, Vo2DoseResponsePayload } from "@/types/analysis";
import Vo2DoseResponse from "./Vo2DoseResponse";

function group(
  overrides: Partial<Vo2DoseResponseGroup> & Pick<Vo2DoseResponseGroup, "group_id">,
): Vo2DoseResponseGroup {
  return {
    min_session_count: 0,
    max_session_count: 0,
    block_count: 4,
    median_vo2_session_count: 0,
    median_vo2_sessions_per_week: 0,
    median_threshold_session_count: 5,
    median_weekly_tss: 260,
    median_speed_change_pct: 0.6,
    mean_speed_change_pct: 0.5,
    q1_speed_change_pct: 0.2,
    q3_speed_change_pct: 0.9,
    min_speed_change_pct: -0.2,
    max_speed_change_pct: 1.1,
    improved_block_count: 3,
    unchanged_block_count: 1,
    declined_block_count: 0,
    improvement_rate_pct: 75,
    median_classification_coverage_pct: 100,
    fully_classified_block_count: 4,
    partially_classified_block_count: 0,
    unknown_running_activity_count: 0,
    block_ids: ["a", "b", "c", "d"],
    data_quality: "LIMITED",
    quality_flags: ["LIMITED"],
    leave_one_out_median_min_pct: 0.4,
    leave_one_out_median_max_pct: 0.8,
    median_direction_stable: true,
    ...overrides,
  };
}

function dose(overrides: Partial<Vo2DoseResponsePayload> = {}): Vo2DoseResponsePayload {
  return {
    status: "COMPARABLE_GROUPS",
    method: "test",
    exposure_unit: "vo2_sessions_per_28_days",
    valid_block_count: 15,
    minimum_comparison_group_size: 3,
    populated_group_count: 4,
    comparable_group_count: 3,
    groups: [
      group({ group_id: "ZERO" }),
      group({
        group_id: "ONE_TO_TWO",
        min_session_count: 1,
        max_session_count: 2,
        block_count: 5,
        median_vo2_session_count: 1.5,
        median_threshold_session_count: 4,
        median_weekly_tss: 1250,
        median_speed_change_pct: 1.9,
        data_quality: "MORE_OBSERVATIONS",
        quality_flags: [],
      }),
      group({
        group_id: "THREE_TO_FOUR",
        min_session_count: 3,
        max_session_count: 4,
        block_count: 0,
        median_weekly_tss: null,
        median_threshold_session_count: null,
        median_speed_change_pct: null,
        improvement_rate_pct: null,
        data_quality: "NO_DATA",
        quality_flags: [],
        improved_block_count: 0,
      }),
      group({
        group_id: "FIVE_OR_MORE",
        min_session_count: 5,
        max_session_count: null,
        block_count: 2,
        median_vo2_session_count: 6,
        median_threshold_session_count: 2,
        median_weekly_tss: 340,
        median_speed_change_pct: 0.8,
        data_quality: "VERY_LIMITED",
        quality_flags: ["VERY_LIMITED"],
        leave_one_out_median_min_pct: null,
        leave_one_out_median_max_pct: null,
        median_direction_stable: null,
      }),
    ],
    comparisons: [{
      from_group: "ZERO",
      to_group: "ONE_TO_TWO",
      median_vo2_session_count_difference: 1.5,
      median_threshold_session_count_difference: -1,
      median_speed_change_difference_pp: 1.3,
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

it("viser frekvensgrupper, median terskelfrekvens og skjuler tomme grupper", () => {
  render(<Vo2DoseResponse doseResponse={dose()} />);
  expect(screen.getByText("Fremgang ved ulik VO₂-frekvens")).toBeInTheDocument();
  expect(screen.getByText("Ingen identifiserte VO2-økter")).toBeInTheDocument();
  expect(screen.getByText("1–2 økter")).toBeInTheDocument();
  expect(screen.getByText("5 eller flere økter")).toBeInTheDocument();
  expect(screen.queryByText("3–4 økter")).not.toBeInTheDocument();
  expect(screen.getByText("Median antall terskeløkter")).toBeInTheDocument();
  const oneToTwo = screen.getByText("1–2 økter").closest("tr");
  expect(oneToTwo).toHaveTextContent("4");
  const fiveOrMore = screen.getByText("5 eller flere økter").closest("tr");
  expect(fiveOrMore).toHaveTextContent("2");
  expect(screen.getAllByText("Svært begrenset grunnlag").length).toBeGreaterThan(0);
  expect(screen.getByText("+0,60 %")).toBeInTheDocument();
  expect(screen.getByText("+1,90 %")).toBeInTheDocument();
  expect(screen.getByText("1 250")).toBeInTheDocument();
  expect(screen.queryByText(/anbefalt/i)).not.toBeInTheDocument();
  expect(screen.queryByText(/optimal/i)).not.toBeInTheDocument();
});

it("viser begrenset grunnlag og tomme grupper", () => {
  render(
    <Vo2DoseResponse
      doseResponse={dose({
        status: "INSUFFICIENT_DATA",
        groups: dose().groups.map((item) => ({
          ...item,
          block_count: 0,
          data_quality: "NO_DATA",
          median_speed_change_pct: null,
          median_weekly_tss: null,
          median_threshold_session_count: null,
        })),
        comparisons: [],
      })}
    />,
  );
  expect(screen.getByText("Ingen godkjente analyseperioder kan grupperes etter VO2-frekvens.")).toBeInTheDocument();
  expect(screen.getByText(/få sammenlignbare perioder/)).toBeInTheDocument();
  expect(screen.queryByText("0 %")).not.toBeInTheDocument();
});

it("viser advarsel om uklassifiserte aktiviteter og samvariasjon", () => {
  render(
    <Vo2DoseResponse
      doseResponse={dose({
        quality_flags: [
          "ZERO_VO2_WITH_UNKNOWN_ACTIVITIES",
          "HIGH_LOAD_CONFOUNDING_RISK",
          "HIGH_THRESHOLD_CONFOUNDING_RISK",
        ],
      })}
      loadConfounding={{
        status: "VALID",
        spearman_rho: 0.82,
        quality_reasons: [],
        confounding_risk: true,
      }}
      thresholdConfounding={{
        status: "VALID",
        spearman_rho: -0.78,
        quality_reasons: [],
        confounding_risk: true,
      }}
    />,
  );
  expect(screen.getAllByText(/mangler klassifisering/).length).toBeGreaterThan(0);
  expect(screen.getByText(/Ukjente aktiviteter kan inneholde intervalltrening/)).toBeInTheDocument();
  expect(screen.getByText(/høyere samlet treningsbelastning/)).toBeInTheDocument();
  expect(screen.getByText(/hadde også færre terskeløkter/)).toBeInTheDocument();
});

it("viser positiv samvariasjon med terskeløkter", () => {
  render(
    <Vo2DoseResponse
      doseResponse={dose({ quality_flags: ["HIGH_THRESHOLD_CONFOUNDING_RISK"] })}
      thresholdConfounding={{
        status: "VALID",
        spearman_rho: 0.81,
        quality_reasons: [],
        confounding_risk: true,
      }}
    />,
  );
  expect(screen.getByText(/hadde også flere terskeløkter/)).toBeInTheDocument();
  expect(screen.queryByText(/hadde også færre terskeløkter/)).not.toBeInTheDocument();
});

it("viser fremgang og sensitivitet i detaljvisningen", () => {
  render(<Vo2DoseResponse doseResponse={dose({ status: "DESCRIPTIVE_ONLY", comparisons: [] })} />);
  expect(screen.getByText("Ingen tilgjengelige gruppeforskjeller.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Vis fremgang og sensitivitet" }));
  expect(screen.getAllByText(/Perioder med fremgang/).length).toBeGreaterThan(0);
  expect(screen.getAllByText(/Median når én periode fjernes/).length).toBeGreaterThan(0);
  expect(screen.getByText(/ikke et statistisk konfidensintervall/)).toBeInTheDocument();
});

it("tåler manglende dose_response i eldre API-respons", () => {
  render(<Vo2DoseResponse doseResponse={null} />);
  expect(screen.getAllByText(/finnes ikke i denne analyseresponsen/).length).toBeGreaterThan(0);
  expect(screen.getByText("Historisk underbygde øktfrekvenser")).toBeInTheDocument();
  expect(screen.getByText(/Datagrunnlaget er foreløpig ikke tilstrekkelig til å identifisere en øktfrekvens/)).toBeInTheDocument();
});

it("viser hvorfor ingen VO2-frekvens kan kvalifiseres", () => {
  render(
    <Vo2DoseResponse
      doseResponse={dose()}
      individualFrequencyRanges={{
        status: "INSUFFICIENT_DATA",
        exposure_unit: "vo2_sessions_per_28_days",
        analysis_period: { start: "2023-12-22", end: "2026-12-21" },
        split_date: "2025-06-21",
        valid_block_count: 0,
        fully_classified_block_count: 0,
        excluded_block_count: 0,
        exclusion_counts: {},
        groups: [],
        qualified_range_ids: [],
        qualified_range_count: 0,
        quality_reasons: ["INSUFFICIENT_BLOCKS", "NO_QUALIFIED_FREQUENCY"],
        quality_flags: [],
        method: "test",
        limitations: "test",
      }}
    />,
  );
  expect(screen.getByText("Historisk underbygde øktfrekvenser")).toBeInTheDocument();
  expect(screen.getByText(/Datagrunnlaget er foreløpig ikke tilstrekkelig til å identifisere en øktfrekvens/)).toBeInTheDocument();
  expect(screen.getByText(/For få godkjente analyseperioder/)).toBeInTheDocument();
  expect(screen.queryByText("Gjentatt historisk fremgang")).not.toBeInTheDocument();
});
