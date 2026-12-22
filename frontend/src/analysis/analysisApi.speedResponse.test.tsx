import { recoveryCoverageQueryKey, speedResponseParams, speedResponseQueryKey } from "./analysisApi";

it("sender klassifiseringsparametere bare når de er aktivert", () => {
  expect(speedResponseParams(150, 36).toString()).toBe("target_hr_bpm=150&months=36");
  expect(
    speedResponseParams(140, 24, "2026-12-21", {
      useFitIntervalFallback: true,
      useManualSessionReviews: false,
    }).toString(),
  ).toBe("target_hr_bpm=140&months=24&day=2026-12-21&use_fit_interval_fallback=true");
  expect(
    speedResponseParams(150, 36, undefined, {
      useFitIntervalFallback: false,
      useManualSessionReviews: true,
    }).toString(),
  ).toBe("target_hr_bpm=150&months=36&use_manual_session_reviews=true");
  expect(
    speedResponseParams(150, 36, undefined, {
      useFitIntervalFallback: true,
      useManualSessionReviews: true,
    }).toString(),
  ).toBe(
    "target_hr_bpm=150&months=36&use_fit_interval_fallback=true&use_manual_session_reviews=true",
  );
});

it("skiller cache-nøkler på puls, historikk, dato og klassifiseringsgrunnlag", () => {
  const baseline = speedResponseQueryKey("threshold-speed-response", 150, 36);
  const manual = speedResponseQueryKey("threshold-speed-response", 150, 36, undefined, {
    useManualSessionReviews: true,
  });
  const fit = speedResponseQueryKey("threshold-speed-response", 150, 36, undefined, {
    useFitIntervalFallback: true,
  });
  const both = speedResponseQueryKey("threshold-speed-response", 150, 36, "2026-12-21", {
    useFitIntervalFallback: true,
    useManualSessionReviews: true,
  });
  expect(baseline).not.toEqual(manual);
  expect(manual).not.toEqual(fit);
  expect(fit).not.toEqual(both);
  expect(speedResponseQueryKey("threshold-speed-response", 140, 36)).not.toEqual(baseline);
  expect(speedResponseQueryKey("threshold-speed-response", 150, 24)).not.toEqual(baseline);
  expect(speedResponseQueryKey("load-speed-response", 150, 36)).toEqual([
    "analysis",
    "load-speed-response",
    150,
    36,
    null,
    false,
    false,
  ]);
});

it("skiller samlet evidens på puls, historikk og klassifiseringsgrunnlag", () => {
  const baseline = speedResponseQueryKey("training-response-evidence", 150, 36);
  expect(speedResponseQueryKey("training-response-evidence", 140, 36)).not.toEqual(baseline);
  expect(speedResponseQueryKey("training-response-evidence", 150, 24)).not.toEqual(baseline);
  expect(
    speedResponseQueryKey("training-response-evidence", 150, 36, undefined, { useManualSessionReviews: true }),
  ).not.toEqual(baseline);
  expect(
    speedResponseParams(150, 36, undefined, { useFitIntervalFallback: true, useManualSessionReviews: true }).toString(),
  ).toBe("target_hr_bpm=150&months=36&use_fit_interval_fallback=true&use_manual_session_reviews=true");
});

it("skiller dekningsnøkkel på puls, dato og klassifisering", () => {
  const baseline = recoveryCoverageQueryKey(150);
  expect(recoveryCoverageQueryKey(140)).not.toEqual(baseline);
  expect(recoveryCoverageQueryKey(150, "2026-12-21")).not.toEqual(baseline);
  expect(recoveryCoverageQueryKey(150, undefined, { useManualSessionReviews: true })).not.toEqual(baseline);
  expect(recoveryCoverageQueryKey(150, undefined, { useFitIntervalFallback: true })).not.toEqual(baseline);
});
