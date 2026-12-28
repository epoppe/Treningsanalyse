import { ANALYSIS_AREAS, areaHref, parseAreaView, resolveAnalysisArea, viewHref } from "./analysisAreas";

describe("analyseområder", () => {
  it("har de fire hovedområdene", () => {
    expect(ANALYSIS_AREAS.map((area) => area.label)).toEqual(["Form", "Belastning", "Restitusjon", "Sammenhenger"]);
  });

  it("gir kontrollert standard for ugyldig visning", () => {
    const form = ANALYSIS_AREAS[0];
    expect(parseAreaView(form, "vo2max")).toBe("vo2max");
    expect(parseAreaView(form, "ukjent")).toBe("oversikt");
    expect(parseAreaView(form, null)).toBe("oversikt");
  });

  it("bygger delbare lenker", () => {
    expect(areaHref("form")).toBe("/analyse/form");
    expect(areaHref("restitusjon", "sovn", { period: "90d" })).toBe("/analyse/restitusjon?visning=sovn&period=90d");
    expect(resolveAnalysisArea("/analyse/form")).toBe("form");
  });

  it("bevarer periode når visningen byttes", () => {
    expect(viewHref("/analyse/form", "vo2max", "period=6m&visning=formutvikling")).toBe("/analyse/form?period=6m&visning=vo2max");
    expect(viewHref("/analyse/belastning", "oversikt", "period=90d&visning=historikk")).toBe("/analyse/belastning?period=90d");
  });

  it("oversetter eller fjerner filtre som betyr noe annet i målvisningen", () => {
    expect(viewHref("/analyse/restitusjon", "sovn", "period=90d&metrics=fitness.ctl&visning=oversikt")).toBe("/analyse/restitusjon?period=3m&visning=sovn");
    expect(viewHref("/analyse/form", "vo2max", "period=6m&metrics=fitness.ctl")).toBe("/analyse/form?period=6m&visning=vo2max");
  });
});

