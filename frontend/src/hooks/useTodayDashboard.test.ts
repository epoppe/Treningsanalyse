import { coachingPending, coachingTerminal } from "./useTodayDashboard";

describe("coaching status helpers", () => {
  it("poller bare mens beregning pågår", () => {
    expect(coachingPending("REFRESHING")).toBe(true);
    expect(coachingPending("QUEUED")).toBe(true);
    expect(coachingPending("STALE")).toBe(true);
    expect(coachingPending("FAILED")).toBe(false);
    expect(coachingPending("TIMEOUT")).toBe(false);
    expect(coachingPending("READY")).toBe(false);
  });

  it("regner feil og tidsavbrudd som stabile sluttstatuser", () => {
    expect(coachingTerminal("FAILED")).toBe(true);
    expect(coachingTerminal("TIMEOUT")).toBe(true);
    expect(coachingTerminal("READY")).toBe(true);
    expect(coachingTerminal("REFRESHING")).toBe(false);
  });
});
