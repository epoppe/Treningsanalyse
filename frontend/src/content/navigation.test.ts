import { PRIMARY_NAV, resolveNavArea } from "./navigation";
import { resolveAnalysisArea } from "./analysisAreas";

describe("navigasjonsmodell", () => {
  it("har fire primære arbeidsområder i ønsket rekkefølge", () => {
    expect(PRIMARY_NAV.map((item) => item.label)).toEqual(["I dag", "Plan", "Aktiviteter", "Analyse"]);
  });

  it("gir én aktiv seksjon for sentrale ruter", () => {
    expect(resolveNavArea("/")).toBe("today");
    expect(resolveNavArea("/plan")).toBe("plan");
    expect(resolveNavArea("/aktiviteter")).toBe("activities");
    expect(resolveNavArea("/activities/123")).toBe("activities");
    expect(resolveNavArea("/avspilling/123")).toBe("activities");
    expect(resolveNavArea("/segmenter")).toBe("activities");
    expect(resolveNavArea("/analyse")).toBe("analyse");
    expect(resolveNavArea("/analyse/form")).toBe("analyse");
    expect(resolveNavArea("/analyse?tab=datakvalitet")).toBe("analyse");
    expect(resolveNavArea("/analyse/lopsokonomi")).toBe("analyse");
    expect(resolveNavArea("/ukesanalyse")).toBe("analyse");
    expect(resolveNavArea("/rekorder")).toBe("analyse");
    expect(resolveNavArea("/formutvikling")).toBe("analyse");
    expect(resolveNavArea("/sovn")).toBe("analyse");
    expect(resolveNavArea("/data")).toBe("more");
    expect(resolveNavArea("/synkronisering")).toBe("more");
  });

  it("markerer riktig analyseområde", () => {
    expect(resolveAnalysisArea("/analyse/form")).toBe("form");
    expect(resolveAnalysisArea("/analyse/belastning")).toBe("belastning");
    expect(resolveAnalysisArea("/analyse/restitusjon")).toBe("restitusjon");
    expect(resolveAnalysisArea("/analyse/sammenhenger")).toBe("sammenhenger");
    expect(resolveAnalysisArea("/analyse")).toBeNull();
  });
});
