import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type { LoadDoseResponseGroup, LoadDoseResponsePayload } from "@/types/analysis";
import LoadDoseResponse from "./LoadDoseResponse";

function group(overrides: Partial<LoadDoseResponseGroup> & Pick<LoadDoseResponseGroup, "group_id">): LoadDoseResponseGroup {
  return {
    block_count: 4,
    min_weekly_tss: 180,
    max_weekly_tss: 245,
    median_weekly_tss: 210,
    median_speed_change_pct: 0.6,
    mean_speed_change_pct: 0.5,
    q1_speed_change_pct: 0.1,
    q3_speed_change_pct: 1.2,
    min_speed_change_pct: -0.4,
    max_speed_change_pct: 1.8,
    improved_block_count: 2,
    unchanged_block_count: 1,
    declined_block_count: 1,
    improvement_rate_pct: 50,
    block_ids: ["a", "b", "c", "d"],
    leave_one_out_median_min_pct: 0.2,
    leave_one_out_median_max_pct: 0.9,
    median_direction_stable: true,
    ...overrides,
  };
}

function dose(overrides: Partial<LoadDoseResponsePayload> = {}): LoadDoseResponsePayload {
  return {
    status: "VALID",
    method: "test",
    valid_block_count: 12,
    minimum_block_count: 9,
    minimum_group_size: 3,
    groups: [
      group({ group_id: "LOWER_LOAD" }),
      group({
        group_id: "MIDDLE_LOAD",
        min_weekly_tss: 246,
        max_weekly_tss: 310,
        median_speed_change_pct: 2.8,
        improved_block_count: 4,
        block_count: 5,
      }),
      group({
        group_id: "HIGHER_LOAD",
        min_weekly_tss: 311,
        max_weekly_tss: 385,
        median_speed_change_pct: -1.1,
        improved_block_count: 1,
        block_count: 4,
      }),
    ],
    comparisons: {
      middle_minus_lower_pp: 2.2,
      higher_minus_middle_pp: -3.9,
      higher_minus_lower_pp: -1.7,
    },
    quality_reasons: [],
    quality_flags: [],
    limitations: "test",
    ...overrides,
  };
}

it("viser tre belastningsgrupper med norsk prosentformatering", () => {
  render(<LoadDoseResponse doseResponse={dose()} validBlockCount={12} />);
  expect(screen.getByText("Fremgang ved ulike belastningsnivåer")).toBeInTheDocument();
  expect(screen.getByText("Lavere belastning")).toBeInTheDocument();
  expect(screen.getByText("Middels belastning")).toBeInTheDocument();
  expect(screen.getByText("Høyere belastning")).toBeInTheDocument();
  expect(screen.getByText("180–245 TSS")).toBeInTheDocument();
  expect(screen.getByText("+0,60 %")).toBeInTheDocument();
  expect(screen.getByText("+2,80 %")).toBeInTheDocument();
  expect(screen.getByText("−1,10 %")).toBeInTheDocument();
  expect(screen.getByText("2 av 4")).toBeInTheDocument();
  expect(screen.getByText("4 av 5")).toBeInTheDocument();
  expect(screen.queryByText(/anbefalt belastning/i)).not.toBeInTheDocument();
  expect(screen.queryByText(/beste gruppe/i)).not.toBeInTheDocument();
  expect(screen.getByText("Analysen dokumenterer ikke hvilken treningsbelastning som er optimal for deg.")).toBeInTheDocument();
});

it("viser null prosent endring", () => {
  render(
    <LoadDoseResponse
      doseResponse={dose({
        groups: [
          group({ group_id: "LOWER_LOAD", median_speed_change_pct: 0 }),
          group({ group_id: "MIDDLE_LOAD", median_speed_change_pct: 1 }),
          group({ group_id: "HIGHER_LOAD", median_speed_change_pct: 2 }),
        ],
      })}
    />,
  );
  expect(screen.getByText("0,00 %")).toBeInTheDocument();
});

it("viser utilstrekkelig datagrunnlag og faktisk antall perioder", () => {
  render(
    <LoadDoseResponse
      doseResponse={dose({
        status: "INSUFFICIENT_DATA",
        valid_block_count: 6,
        groups: [],
        quality_reasons: ["INSUFFICIENT_BLOCKS"],
        quality_flags: ["LIMITED_LOAD_VARIATION"],
      })}
      validBlockCount={6}
    />,
  );
  expect(screen.getByText("Vi trenger minst 9 godkjente analyseperioder for å sammenligne tre belastningsnivåer.")).toBeInTheDocument();
  expect(screen.getByText("Godkjente analyseperioder: 6")).toBeInTheDocument();
  expect(screen.getByText("For få godkjente analyseperioder")).toBeInTheDocument();
  expect(screen.getByText("Variasjonen i ukentlig TSS er svært begrenset")).toBeInTheDocument();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
});

it("tåler manglende dose_response i eldre API-respons", () => {
  render(<LoadDoseResponse validBlockCount={10} />);
  expect(screen.getByText(/finnes ikke i denne analyseresponsen/)).toBeInTheDocument();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
});

it("viser spredning og sensitivitet i sammenleggbar detaljvisning", () => {
  render(
    <LoadDoseResponse
      doseResponse={dose({
        quality_flags: ["SMALL_GROUP_SIZE", "UNSTABLE_GROUP_MEDIAN"],
        groups: [
          group({ group_id: "LOWER_LOAD", median_direction_stable: false, leave_one_out_median_min_pct: -0.5, leave_one_out_median_max_pct: 0.8 }),
          group({ group_id: "MIDDLE_LOAD" }),
          group({ group_id: "HIGHER_LOAD" }),
        ],
      })}
    />,
  );
  expect(screen.getByText("Minst én belastningsgruppe har bare tre analyseperioder")).toBeInTheDocument();
  expect(screen.queryByText(/Median når én periode fjernes/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Vis spredning og sensitivitet" }));
  expect(screen.getAllByText(/Median når én periode fjernes/).length).toBe(3);
  expect(screen.getByText(/ikke et statistisk konfidensintervall/)).toBeInTheDocument();
  expect(screen.getByText(/\+2,2 prosentpoeng/)).toBeInTheDocument();
});

it("viser metodeforklaringen", () => {
  render(<LoadDoseResponse doseResponse={dose()} />);
  expect(
    screen.getByText("Treningsperiodene er delt i tre grupper etter din historiske treningsbelastning. Hver gruppe viser median endring i løpsfart ved samme puls."),
  ).toBeInTheDocument();
  expect(screen.getByText("Analysen dokumenterer ikke hvilken treningsbelastning som er optimal for deg.")).toBeInTheDocument();
});
