import { PRIMARY_NAV, resolveNavArea } from "./navigation";

describe("navigasjonsmodell", () => {
  it("har fem overordnede områder i ønsket rekkefølge", () => {
    expect(PRIMARY_NAV.map((item) => item.label)).toEqual(["I dag", "Plan", "Aktiviteter", "Analyse"]);
  });

  it("gir én aktiv seksjon for sentrale ruter", () => {
    expect(resolveNavArea("/")).toBe("today");
    expect(resolveNavArea("/plan")).toBe("plan");
    expect(resolveNavArea("/aktiviteter")).toBe("activities");
    expect(resolveNavArea("/activities/123")).toBe("activities");
    expect(resolveNavArea("/avspilling/123")).toBe("activities");
    expect(resolveNavArea("/analyse")).toBe("analyse");
    expect(resolveNavArea("/analyse?tab=datakvalitet")).toBe("analyse");
    expect(resolveNavArea("/analyse/lopsokonomi")).toBe("analyse");
    expect(resolveNavArea("/ukesanalyse")).toBe("more");
    expect(resolveNavArea("/rekorder")).toBe("more");
    expect(resolveNavArea("/segmenter")).toBe("more");
    expect(resolveNavArea("/formutvikling")).toBe("more");
  });
});
