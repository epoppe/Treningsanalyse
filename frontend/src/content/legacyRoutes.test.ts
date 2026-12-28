import { isLegacyLoop, mapLegacyAnalyseQuery, mapLegacyPath } from "./legacyRoutes";

describe("gamle lenker", () => {
  it("sender representative gamle ruter til riktig visning", () => {
    expect(mapLegacyPath("/formutvikling")).toBe("/analyse/form?visning=formutvikling");
    expect(mapLegacyPath("/vo2max")).toBe("/analyse/form?visning=vo2max");
    expect(mapLegacyPath("/sovn")).toBe("/analyse/restitusjon?visning=sovn");
    expect(mapLegacyPath("/hrv", "period=6m")).toBe("/analyse/restitusjon?visning=hrv&period=6m");
    expect(mapLegacyPath("/training-stress")).toBe("/analyse/belastning?visning=training-stress");
    expect(mapLegacyPath("/statistikk")).toBe("/analyse/belastning?visning=statistikk");
    expect(mapLegacyPath("/analytics")).toBe("/analyse/belastning?visning=avansert");
    expect(mapLegacyPath("/sammenhenger")).toBe("/analyse/sammenhenger?visning=faktorer");
    expect(mapLegacyPath("/rekorder", "tab=history&distance=5000")).toContain("tab=history");
    expect(mapLegacyPath("/ukesanalyse")).toBe("/analyse/form?visning=lopsokonomi");
    expect(mapLegacyPath("/analyse/lopsokonomi")).toBe("/analyse/form?visning=lopsokonomi");
  });

  it("mapper gamle analysefaner uten å sende alt til forsiden", () => {
    expect(mapLegacyAnalyseQuery({ tab: "datakvalitet" })).toBe("/data/kvalitet");
    expect(mapLegacyAnalyseQuery({ tab: "sammenhenger", period: "90d" })).toBe("/analyse/sammenhenger?period=90d");
    expect(mapLegacyAnalyseQuery({ tab: "utvikling", metrics: "fitness.ctl,fitness.atl" })).toBe("/analyse/belastning?metrics=fitness.ctl%2Cfitness.atl");
    expect(mapLegacyAnalyseQuery({ tab: "utvikling", metrics: "cardio.hrv_7d,fitness.atl" })).toContain("/analyse/restitusjon");
    expect(mapLegacyAnalyseQuery({ tab: "personlig" })).toBe("/analyse/form");
    expect(mapLegacyAnalyseQuery({ tab: "ukjent" })).toBe("/analyse");
    expect(mapLegacyAnalyseQuery({})).toBeNull();
  });

  it("lager ikke redirect-løkker", () => {
    expect(isLegacyLoop("/sovn", "/analyse/restitusjon?visning=sovn")).toBe(false);
    expect(mapLegacyPath("/analyse/form")).toBeNull();
    expect(mapLegacyPath("/analyse/lopsokonomi")).not.toBe("/ukesanalyse");
  });
});
