import {
  compareBlockSets,
  correlationDelta,
  groupFitSummaries,
  groupManualSummaries,
  includedBlockIds,
  sensitivityNotes,
} from "./trainingResponseBasis";

it("bruker blokkidentitet og ikke bare antall", () => {
  const baseline = includedBlockIds(
    [
      { start_date: "2024-01-01", end_date: "2024-03-10", load_start: "2024-01-22", load_end: "2024-02-18", threshold_valid: true },
      { start_date: "2024-03-11", end_date: "2024-05-19", load_start: "2024-04-01", load_end: "2024-04-28", threshold_valid: true },
    ],
    "threshold_valid",
  );
  const selected = includedBlockIds(
    [
      { start_date: "2024-01-01", end_date: "2024-03-10", load_start: "2024-01-22", load_end: "2024-02-18", threshold_valid: true },
      { start_date: "2024-05-20", end_date: "2024-07-28", load_start: "2024-06-10", load_end: "2024-07-07", threshold_valid: true },
    ],
    "threshold_valid",
  );
  const comparison = compareBlockSets(baseline, selected);
  expect(baseline).toHaveLength(2);
  expect(selected).toHaveLength(2);
  expect(comparison.identical).toBe(false);
  expect(comparison.sharedCount).toBe(1);
  expect(comparison.addedCount).toBe(1);
  expect(comparison.removedCount).toBe(1);
});

it("beregner delta bare når begge korrelasjonene finnes", () => {
  expect(correlationDelta(0.38, 0.61, true, true)).toBeCloseTo(0.23);
  expect(correlationDelta(0.61, 0.38, true, true)).toBeCloseTo(-0.23);
  expect(correlationDelta(0, 0.1, true, true)).toBeCloseTo(0.1);
  expect(correlationDelta(null, 0.4, false, true)).toBeNull();
  expect(correlationDelta(0.4, null, true, false)).toBeNull();
});

it("grupperer like oppsummeringer uten å summere dem", () => {
  const manual = {
    reviewed_activity_count: 4,
    confirmed_activity_count: 3,
    corrected_activity_count: 1,
    classification_changed_count: 1,
    manual_review_coverage_pct: 25,
    manual_classified_without_thresholds_count: 0,
  };
  const fit = {
    evaluated_activity_count: 30,
    fit_fallback_attempted_count: 2,
    fit_fallback_used_count: 0,
    fit_unavailable_count: 2,
    fit_quality_rejected_count: 0,
    fit_processing_error_count: 0,
  };
  expect(groupManualSummaries([
    { source: "Terskeltrening", summary: manual },
    { source: "VO2-intervaller", summary: manual },
  ])).toHaveLength(1);
  expect(groupFitSummaries([
    { source: "Terskeltrening", summary: fit },
    { source: "VO2-intervaller", summary: fit },
  ])[0].summary.evaluated_activity_count).toBe(30);
});

it("markerer fortegnsskifte og stor endring", () => {
  expect(
    sensitivityNotes({
      baselineRho: 0.3,
      selectedRho: -0.2,
      baselineStable: true,
      selectedStable: true,
      blocksIdentical: true,
    }),
  ).toEqual(expect.arrayContaining(["Sammenhengen endres når analysegrunnlaget endres.", "Sammenhengen skifter retning."]));
});
