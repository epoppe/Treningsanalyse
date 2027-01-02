import { parseAreaView, ANALYSIS_AREAS } from "./analysisAreas";
import { compatibleViewParams } from "./analysisFilters";
import { monthPeriodRange, translatePeriod } from "../lib/displayPeriod";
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
    expect(mapLegacyAnalyseQuery({ tab: "historikk", period: "90d" })).toBe("/analyse/belastning?visning=historikk&period=90d");
    expect(mapLegacyAnalyseQuery({ tab: "historikk" }, "#uke")).toBe("/analyse/belastning?visning=historikk#uke");
    expect(mapLegacyAnalyseQuery({ tab: "ukjent" })).toBe("/analyse");
    expect(mapLegacyAnalyseQuery({})).toBeNull();
  });

  it("gir mottakersiden en tolkbar historikk-URL", () => {
    const destination = mapLegacyAnalyseQuery({ tab: "historikk", period: "90d" }, "#uke");
    expect(destination).toBe("/analyse/belastning?visning=historikk&period=90d#uke");
    const url = new URL(destination || "", "http://local.test");
    expect(url.searchParams.get("visning")).toBe("historikk");
    expect(url.searchParams.get("period")).toBe("90d");
    expect(url.hash).toBe("#uke");
    const load = ANALYSIS_AREAS.find((area) => area.id === "belastning");
    expect(parseAreaView(load!, url.searchParams.get("visning"))).toBe("historikk");
  });

  it("oversetter søvnperiode fra gammel restitusjonslenke til datogrense", () => {
    const destination = mapLegacyPath("/sovn", "period=90d");
    expect(destination).toBe("/analyse/restitusjon?visning=sovn&period=90d");
    const url = new URL(destination || "", "http://local.test");
    const params = compatibleViewParams("/analyse/restitusjon", "sovn", url.searchParams);
    expect(params.get("period")).toBe("3m");
    const range = monthPeriodRange(translatePeriod(params.get("period"), "month") || "3m", new Date("2026-12-28T12:00:00"));
    expect(range.start).toBe("2026-09-28");
    expect(range.end).toBe("2026-12-28");
  });

  it("lager ikke redirect-løkker", () => {
    expect(isLegacyLoop("/sovn", "/analyse/restitusjon?visning=sovn")).toBe(false);
    expect(mapLegacyPath("/analyse/form")).toBeNull();
    expect(mapLegacyPath("/analyse/lopsokonomi")).not.toBe("/ukesanalyse");
  });
});
