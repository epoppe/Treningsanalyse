import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import type { LoadDoseResponseGroup, LoadDoseResponsePayload, LoadMarginalPattern, LoadMarginalResponsePayload } from "@/types/analysis";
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

function marginal(overrides: Partial<LoadMarginalResponsePayload> = {}): LoadMarginalResponsePayload {
  return {
    status: "VALID",
    lower_to_middle_tss_delta: 75,
    middle_to_higher_tss_delta: 75,
    lower_to_middle_pp_per_100_tss: 2.5,
    middle_to_higher_pp_per_100_tss: 0.4,
    slope_change_pp_per_100_tss: -2.1,
    observed_pattern: "POSSIBLE_DIMINISHING_RETURNS",
    pattern_stability: "STABLE",
    interpretation_available: true,
    sensitivity: {
      leave_one_out_total_count: 12,
      leave_one_out_valid_count: 12,
      leave_one_out_invalid_count: 0,
      same_pattern_count: 10,
      same_pattern_pct: 83.3,
      lower_slope_min: 2.1,
      lower_slope_max: 2.8,
      higher_slope_min: 0.2,
      higher_slope_max: 0.6,
      pattern_stability: "STABLE",
    },
    quality_flags: [],
    quality_reasons: [],
    limitations: "test",
    ...overrides,
  };
}

it.each([
  ["CONTINUED_POSITIVE_ASSOCIATION", "Høyere belastning var forbundet med større fremgang gjennom de observerte nivåene."],
  ["POSSIBLE_DIMINISHING_RETURNS", "Periodene med høyere belastning viste fortsatt større fremgang, men forskjellen var mindre per ekstra belastningsenhet."],
  ["POSSIBLE_PLATEAU", "Det var liten forskjell i fremgang mellom middels og høyere belastning."],
  ["POSSIBLE_REVERSAL", "Periodene med høyest belastning hadde lavere median fremgang enn periodene med middels belastning."],
  ["NO_CLEAR_PATTERN", "Det er ikke noe tydelig mønster i hvordan fremgangen varierer mellom belastningsnivåene."],
] as Array<[LoadMarginalPattern, string]>)("viser mønsteret %s", (pattern, text) => {
  render(<LoadDoseResponse doseResponse={dose({ marginal_response: marginal({ observed_pattern: pattern }) })} />);
  expect(screen.getByText("Utbytte ved økende treningsbelastning")).toBeInTheDocument();
  expect(screen.getByText(text)).toBeInTheDocument();
  expect(screen.getByText("Lavere belastning")).toBeInTheDocument();
  expect(screen.queryByText(/Du trener for mye/)).not.toBeInTheDocument();
  expect(screen.queryByText(/optimal TSS/i)).not.toBeInTheDocument();
});

it("viser belastningsforskjell og prosentpoeng med norsk formatering", () => {
  render(<LoadDoseResponse doseResponse={dose({
    comparisons: { middle_minus_lower_pp: 1.9, higher_minus_middle_pp: 0.3, higher_minus_lower_pp: 2.2 },
    marginal_response: marginal(),
  })} />);
  expect(screen.getByText("Lavere → middels belastning")).toBeInTheDocument();
  expect(screen.getAllByText("+75 ukentlige TSS")).toHaveLength(2);
  expect(screen.getByText("+1,9 prosentpoeng i median fremgang")).toBeInTheDocument();
  expect(screen.getByText("+0,3 prosentpoeng i median fremgang")).toBeInTheDocument();
  expect(screen.getByText("Samme mønster i 10 av 12 beregninger når én periode ble fjernet.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Vis spredning og sensitivitet" }));
  expect(screen.getByText(/\+2,5 prosentpoeng per 100 ukentlige TSS/)).toBeInTheDocument();
});

it("viser forsiktighet når mønsteret er ustabilt", () => {
  render(<LoadDoseResponse doseResponse={dose({
    marginal_response: marginal({
      pattern_stability: "UNSTABLE",
      interpretation_available: false,
      quality_flags: ["UNSTABLE_DOSE_RESPONSE_PATTERN"],
      sensitivity: {
        leave_one_out_total_count: 9,
        leave_one_out_valid_count: 9,
        leave_one_out_invalid_count: 0,
        same_pattern_count: 4,
        same_pattern_pct: 44.4,
        lower_slope_min: 1,
        lower_slope_max: 3,
        higher_slope_min: -1,
        higher_slope_max: 2,
        pattern_stability: "UNSTABLE",
      },
    }),
  })} />);
  expect(screen.getByRole("table")).toBeInTheDocument();
  expect(screen.getByText("Mønsteret endres når enkeltperioder fjernes. Resultatet bør derfor tolkes med stor forsiktighet.")).toBeInTheDocument();
  expect(screen.getByText(/for begrenset til å fremheve et mønster/)).toBeInTheDocument();
  expect(screen.queryByText("Periodene med høyere belastning viste fortsatt større fremgang, men forskjellen var mindre per ekstra belastningsenhet.")).not.toBeInTheDocument();
});

it("beholder dose-respons-tabellen når marginal_response mangler eller er utilstrekkelig", () => {
  const { rerender } = render(<LoadDoseResponse doseResponse={dose()} />);
  expect(screen.getByRole("table")).toBeInTheDocument();
  expect(screen.getByText(/finnes ikke i denne analyseresponsen. Tabellen over vises likevel/)).toBeInTheDocument();

  rerender(<LoadDoseResponse doseResponse={dose({
    marginal_response: marginal({
      status: "INSUFFICIENT_DATA",
      observed_pattern: "INSUFFICIENT_DATA",
      pattern_stability: "INSUFFICIENT_DATA",
      interpretation_available: false,
      lower_to_middle_tss_delta: 5,
      middle_to_higher_tss_delta: 5,
      lower_to_middle_pp_per_100_tss: null,
      middle_to_higher_pp_per_100_tss: null,
      slope_change_pp_per_100_tss: null,
      quality_reasons: ["INSUFFICIENT_TSS_SEPARATION"],
    }),
  })} />);
  expect(screen.getByRole("table")).toBeInTheDocument();
  expect(screen.getByText("Det er ikke tilstrekkelig grunnlag til å sammenligne utbyttet mellom belastningsnivåene.")).toBeInTheDocument();
  expect(screen.getByText("Forskjellen mellom gruppenes medianbelastning er for liten til å beregne stigningstall")).toBeInTheDocument();
});

it("gjør ingen egne API-kall", () => {
  const fetchMock = jest.fn();
  const originalFetch = global.fetch;
  global.fetch = fetchMock;
  render(<LoadDoseResponse doseResponse={dose({ marginal_response: marginal() })} />);
  expect(screen.getByText("Utbytte ved økende treningsbelastning")).toBeInTheDocument();
  expect(fetchMock).not.toHaveBeenCalled();
  global.fetch = originalFetch;
});

it("viser metodeforklaringen", () => {
  render(<LoadDoseResponse doseResponse={dose()} />);
  expect(
    screen.getByText("Treningsperiodene er delt i tre grupper etter din historiske treningsbelastning. Hver gruppe viser median endring i løpsfart ved samme puls."),
  ).toBeInTheDocument();
  expect(screen.getByText("Analysen dokumenterer ikke hvilken treningsbelastning som er optimal for deg.")).toBeInTheDocument();
});
