import { QueryClient } from "@tanstack/react-query";
import { healthKeys } from "@/hooks/useHealthData";
import { analysisKeys } from "@/hooks/useAnalysis";
import { invalidateAfterRepair, invalidateAfterSync } from "./queryInvalidation";

describe("query keys and invalidation", () => {
  it("skiller helseserier på datointervall", () => {
    expect(healthKeys.hrv("2026-01-01", "2026-03-01")).not.toEqual(healthKeys.hrv("2026-02-01", "2026-03-01"));
    expect(healthKeys.stress("2026-01-01", "2026-01-31")).toEqual(["health", "stress", "2026-01-01", "2026-01-31"]);
    expect(analysisKeys.trainingStress("2026-06-01", "2026-12-01")).toEqual([
      "analysis",
      "training-stress",
      "2026-06-01",
      "2026-12-01",
    ]);
  });

  it("reparasjon invaliderer helseserier for alle perioder uten å tømme hele cachen", () => {
    const client = new QueryClient();
    const spy = jest.spyOn(client, "invalidateQueries");
    const clear = jest.spyOn(client, "clear");
    invalidateAfterRepair(client);
    expect(spy).toHaveBeenCalledWith({ queryKey: healthKeys.all });
    expect(spy).toHaveBeenCalledWith({ queryKey: ["health", "timeline"] });
    expect(spy).toHaveBeenCalledWith({ queryKey: ["analysis"] });
    expect(clear).not.toHaveBeenCalled();
  });

  it("synk invaliderer både aktivitetsliste og helsedata", () => {
    const client = new QueryClient();
    const spy = jest.spyOn(client, "invalidateQueries");
    invalidateAfterSync(client);
    expect(spy).toHaveBeenCalledWith({ queryKey: ["activities"] });
    expect(spy).toHaveBeenCalledWith({ queryKey: healthKeys.all });
    expect(spy).toHaveBeenCalledWith({ queryKey: ["data-quality", "analysis-basis"] });
  });
});
