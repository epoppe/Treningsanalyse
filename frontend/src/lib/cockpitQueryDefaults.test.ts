import { shouldRetryCockpit } from "./cockpitQueryDefaults";

describe("cockpit retry", () => {
  it("gjentar ikke langvarig HTTP 500 eller coachingfeil", () => {
    expect(shouldRetryCockpit(0, new Error("Kunne ikke oppdatere treningsanbefalingen."))).toBe(false);
    expect(shouldRetryCockpit(0, new Error("Request failed with status 500"))).toBe(false);
  });

  it("tillater ett nytt forsøk ved vanlig nettverksfeil", () => {
    expect(shouldRetryCockpit(0, new Error("Failed to fetch"))).toBe(true);
    expect(shouldRetryCockpit(1, new Error("Failed to fetch"))).toBe(false);
  });
});
