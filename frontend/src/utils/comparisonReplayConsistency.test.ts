import { comparisonTimeGain, referenceTimeLead, sameConclusion } from "./comparisonTime";
import { formatReferenceTimeLead, timeLead } from "./replay/replayGap";

describe("comparison and replay time definitions", () => {
  it("keeps opposite signs for gain and lead without changing the conclusion", () => {
    const referenceTime = 300;
    const comparisonTime = 280;
    expect(comparisonTimeGain(referenceTime, comparisonTime)).toBe(20);
    expect(referenceTimeLead(referenceTime, comparisonTime)).toBe(-20);
    expect(timeLead(referenceTime, comparisonTime)).toBe(-20);
    expect(sameConclusion(referenceTime, comparisonTime)).toBe("comparison_ahead");
    expect(sameConclusion(comparisonTime, referenceTime)).toBe("reference_ahead");
  });

  it("names the reference when showing who is ahead", () => {
    expect(formatReferenceTimeLead(5)).toBe("Referansen 5 s foran");
    expect(formatReferenceTimeLead(-5)).toBe("Referansen 5 s bak");
    expect(formatReferenceTimeLead(0)).toBe("Lik passeringstid");
  });
});
