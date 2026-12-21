import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import ThresholdTimeDoseResponse from "./ThresholdTimeDoseResponse";
import type { ThresholdTimeCoverageDiagnostics, ThresholdTimeResponsePayload } from "@/types/analysis";

function diagnostics(overrides: Partial<ThresholdTimeCoverageDiagnostics> = {}): ThresholdTimeCoverageDiagnostics {
  return {
    total_running_activity_count: 180,
    fit_available_count: 142,
    fit_unavailable_count: 38,
    fit_processing_error_count: 0,
    valid_historical_lt2_count: 160,
    missing_historical_lt2_count: 20,
    valid_duration_count: 180,
    usable_measurement_count: 128,
    excluded_measurement_count: 52,
    fit_coverage_pct: 78.888,
    historical_lt2_coverage_pct: 88.888,
    usable_measurement_coverage_pct: 71.111,
    exclusion_reason_counts: {
      FIT_FILE_MISSING: 38,
      MISSING_HISTORICAL_LT2: 20,
    },
    technical_error_count: 0,
    first_activity_date: "2024-01-02",
    last_activity_date: "2026-11-20",
    first_fit_activity_date: "2024-03-01",
    last_fit_activity_date: "2026-11-20",
    first_historical_lt2_date: "2023-12-01",
    last_historical_lt2_date: "2026-10-01",
    coverage_matrix: {
      fit_and_valid_lt2: 130,
      fit_without_valid_lt2: 12,
      no_fit_with_valid_lt2: 30,
      no_fit_without_valid_lt2: 8,
      unresolved_fit_status: 0,
    },
    coverage_matrix_total: 180,
    monthly_coverage: [
      {
        month: "2024-01",
        running_activity_count: 4,
        fit_available_count: 0,
        historical_lt2_available_count: 0,
        usable_measurement_count: 0,
        fit_coverage_pct: 0,
        historical_lt2_coverage_pct: 0,
        usable_measurement_coverage_pct: 0,
        technical_error_count: 0,
        partial_month: true,
      },
      {
        month: "2026-11",
        running_activity_count: 10,
        fit_available_count: 10,
        historical_lt2_available_count: 10,
        usable_measurement_count: 9,
        fit_coverage_pct: 100,
        historical_lt2_coverage_pct: 100,
        usable_measurement_coverage_pct: 90,
        technical_error_count: 0,
        partial_month: true,
      },
    ],
    monthly_coverage_scope: "Oversikten gjelder bare aktiviteter i belastningsperiodene.",
    block_diagnostics: {
      possible_block_count: 15,
      base_valid_block_count: 12,
      threshold_time_valid_block_count: 7,
      excluded_by_base_quality_count: 3,
      excluded_by_threshold_time_quality_count: 5,
      blocks_with_technical_errors_count: 0,
      block_exclusion_reason_counts: {},
    },
    limitations: [
      "38 av 180 aktiviteter har ingen tilgjengelig lokal FIT-tidsserie.",
      "20 aktiviteter mangler historisk LT2.",
    ],
    ...overrides,
  };
}

function payload(overrides: Partial<ThresholdTimeResponsePayload> = {}): ThresholdTimeResponsePayload {
  return {
    as_of_date: "2026-12-21",
    target_hr_bpm: 150,
    months: 36,
    start_date: "2023-12-21",
    end_date: "2026-12-20",
    possible_block_count: 15,
    valid_block_count: 7,
    excluded_block_count: 8,
    quality: "INSUFFICIENT_DATA",
    quality_reasons: [],
    correlation: {
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_BLOCKS"],
    },
    status: "INSUFFICIENT_DATA",
    running_activity_count: 180,
    activities_with_fit_count: 142,
    activities_with_historical_lt2_count: 160,
    measurable_activity_count: 128,
    fit_coverage_pct: 78.9,
    historical_lt2_coverage_pct: 88.9,
    hr_coverage_pct: 70,
    median_near_lt2_minutes_per_week: null,
    load_confounding: {
      status: "INSUFFICIENT_DATA",
      spearman_rho: null,
      quality_reasons: ["INSUFFICIENT_DATA"],
      high_load_confounding_risk: false,
    },
    dose_response: {
      status: "INSUFFICIENT_DATA",
      groups: [],
      group_count_with_data: 0,
      limitations: "Beskrivende",
    },
    coverage_diagnostics: diagnostics(),
    ...overrides,
  } as ThresholdTimeResponsePayload;
}

function openCoverage() {
  fireEvent.click(screen.getByRole("button", { name: "Datadekning og manglende målinger" }));
}

it("viser full datadekning", () => {
  render(
    <ThresholdTimeDoseResponse
      payload={payload({
        coverage_diagnostics: diagnostics({
          fit_available_count: 180,
          fit_unavailable_count: 0,
          valid_historical_lt2_count: 180,
          missing_historical_lt2_count: 0,
          usable_measurement_count: 180,
          excluded_measurement_count: 0,
          fit_coverage_pct: 100,
          historical_lt2_coverage_pct: 100,
          usable_measurement_coverage_pct: 100,
          limitations: [],
          block_diagnostics: {
            possible_block_count: 15,
            base_valid_block_count: 15,
            threshold_time_valid_block_count: 15,
            excluded_by_base_quality_count: 0,
            excluded_by_threshold_time_quality_count: 0,
            blocks_with_technical_errors_count: 0,
            block_exclusion_reason_counts: {},
          },
        }),
      })}
    />,
  );
  openCoverage();
  expect(screen.getAllByText("180 av 180 · 100 %")).toHaveLength(3);
  expect(screen.queryByText("Det finnes ingen tilgjengelig lokal FIT-tidsserie for enkelte aktiviteter.")).not.toBeInTheDocument();
});

it("viser manglende FIT-data uten å kalle det manglende trening", () => {
  render(
    <ThresholdTimeDoseResponse
      payload={payload({
        coverage_diagnostics: diagnostics({
          fit_available_count: 0,
          fit_unavailable_count: 180,
          fit_coverage_pct: 0,
          usable_measurement_count: 0,
          usable_measurement_coverage_pct: 0,
          limitations: ["180 av 180 aktiviteter har ingen tilgjengelig lokal FIT-tidsserie."],
        }),
      })}
    />,
  );
  openCoverage();
  expect(screen.getByText("Det finnes ingen tilgjengelig lokal FIT-tidsserie for enkelte aktiviteter.")).toBeInTheDocument();
  expect(screen.getAllByText("0 av 180 · 0 %").length).toBeGreaterThan(0);
  expect(screen.queryByText(/Garmin/)).not.toBeInTheDocument();
});

it("viser manglende historisk LT2", () => {
  render(
    <ThresholdTimeDoseResponse
      payload={payload({
        coverage_diagnostics: diagnostics({
          valid_historical_lt2_count: 0,
          missing_historical_lt2_count: 180,
          historical_lt2_coverage_pct: 0,
        }),
      })}
    />,
  );
  openCoverage();
  expect(screen.getByText("Vi mangler en historisk terskelpuls for enkelte av løpeturene dine.")).toBeInTheDocument();
});

it("viser delvis datadekning og flere samtidige årsaker", () => {
  render(<ThresholdTimeDoseResponse payload={payload()} />);
  openCoverage();
  expect(screen.getByText("142 av 180 · 78,9 %")).toBeInTheDocument();
  expect(screen.getByText("160 av 180 · 88,9 %")).toBeInTheDocument();
  expect(screen.getByText("128 av 180 · 71,1 %")).toBeInTheDocument();
  expect(screen.getByText("7 av 15")).toBeInTheDocument();
  expect(screen.getByText("Det finnes ingen tilgjengelig lokal FIT-tidsserie for enkelte aktiviteter.")).toBeInTheDocument();
  expect(screen.getByText("Vi mangler en historisk terskelpuls for enkelte av løpeturene dine.")).toBeInTheDocument();
});

it("skiller teknisk feil fra manglende trening", () => {
  render(
    <ThresholdTimeDoseResponse
      payload={payload({
        coverage_diagnostics: diagnostics({
          fit_available_count: 0,
          fit_unavailable_count: 0,
          fit_processing_error_count: 4,
          technical_error_count: 4,
          fit_coverage_pct: 0,
          limitations: ["4 aktiviteter kunne ikke behandles på grunn av tekniske feil."],
        }),
      })}
    />,
  );
  openCoverage();
  expect(
    screen.getByText("Noen aktivitetstidsserier kunne ikke leses. Dette kan skyldes en teknisk feil i lokal datalagring."),
  ).toBeInTheDocument();
  expect(screen.queryByText("Det finnes ingen tilgjengelig lokal FIT-tidsserie for enkelte aktiviteter.")).not.toBeInTheDocument();
});

it("viser månedlig dekningstabell med antall og prosent", () => {
  render(<ThresholdTimeDoseResponse payload={payload()} />);
  openCoverage();
  fireEvent.click(screen.getByRole("button", { name: "Vis månedlig dekning" }));
  expect(screen.getByText("2024-01")).toBeInTheDocument();
  expect(screen.getByText("2026-11")).toBeInTheDocument();
  expect(screen.getAllByText("Delvis måned").length).toBe(2);
  expect(screen.getAllByText("0 · 0 %").length).toBeGreaterThan(0);
  expect(screen.getAllByText("10 · 100 %").length).toBeGreaterThan(0);
  expect(screen.getByText("Oversikten gjelder bare aktiviteter i belastningsperiodene.")).toBeInTheDocument();
});

it("viser diagnostikk når ingen analyseperioder er gyldige", () => {
  render(
    <ThresholdTimeDoseResponse
      payload={payload({
        valid_block_count: 0,
        coverage_diagnostics: diagnostics({
          block_diagnostics: {
            possible_block_count: 15,
            base_valid_block_count: 12,
            threshold_time_valid_block_count: 0,
            excluded_by_base_quality_count: 3,
            excluded_by_threshold_time_quality_count: 12,
            blocks_with_technical_errors_count: 0,
            block_exclusion_reason_counts: { INSUFFICIENT_HR_COVERAGE: 12 },
          },
        }),
      })}
    />,
  );
  openCoverage();
  expect(screen.getByText("0 av 15")).toBeInTheDocument();
});

it("skiller null prosent fra manglende nevner", () => {
  const { rerender } = render(
    <ThresholdTimeDoseResponse
      payload={payload({
        coverage_diagnostics: diagnostics({
          total_running_activity_count: 0,
          fit_available_count: 0,
          fit_unavailable_count: 0,
          valid_historical_lt2_count: 0,
          missing_historical_lt2_count: 0,
          usable_measurement_count: 0,
          fit_coverage_pct: null,
          historical_lt2_coverage_pct: null,
          usable_measurement_coverage_pct: null,
          limitations: [],
          monthly_coverage: [],
        }),
      })}
    />,
  );
  openCoverage();
  expect(screen.getAllByText("0 av 0 · ikke beregnet").length).toBeGreaterThan(0);
  expect(screen.queryByText("0 av 0 · 0 %")).not.toBeInTheDocument();

  rerender(
    <ThresholdTimeDoseResponse
      payload={payload({
        coverage_diagnostics: diagnostics({
          fit_available_count: 0,
          fit_coverage_pct: 0,
        }),
      })}
    />,
  );
  expect(screen.getByText("0 av 180 · 0 %")).toBeInTheDocument();
});

it("tåler eldre API-respons uten coverage_diagnostics", () => {
  const older = payload();
  delete older.coverage_diagnostics;
  render(<ThresholdTimeDoseResponse payload={older} />);
  openCoverage();
  expect(screen.getByText("Datadekningen er ikke tilgjengelig i denne analyseresponsen.")).toBeInTheDocument();
  expect(screen.getByText("Andel med FIT-tidsserie: 78,9 %")).toBeInTheDocument();
});

it("åpner og lukker datadekningsvisningen", () => {
  render(<ThresholdTimeDoseResponse payload={payload()} />);
  expect(screen.queryByText("FIT-data")).not.toBeInTheDocument();
  openCoverage();
  expect(screen.getByText("FIT-data")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Skjul datadekning og manglende målinger" }));
  expect(screen.queryByText("FIT-data")).not.toBeInTheDocument();
});
