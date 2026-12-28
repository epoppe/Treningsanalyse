import type { AnalysisAreaId } from "@/content/analysisAreas";
import { translatePeriod } from "@/lib/displayPeriod";

const WORKSPACE_VIEWS = new Set(["oversikt", "utvikling", "intensitet", "historikk"]);
const MONTH_VIEWS = new Set(["sovn", "hrv", "hvilepuls", "training-stress", "lopsokonomi", "vo2max", "avansert"]);
const DAY_VIEWS = new Set(["stress", "body-battery"]);
const DATE_VIEWS = new Set(["dagsform", "natt", "dogn"]);

const SHARED = ["visning"];

function vocabularyFor(viewId: string): "month" | "day" | "analysis" | null {
  if (MONTH_VIEWS.has(viewId)) return "month";
  if (DAY_VIEWS.has(viewId)) return "day";
  if (WORKSPACE_VIEWS.has(viewId) || viewId === "faktorer" || viewId === "treningsrespons") return "analysis";
  return null;
}

function allowedKeys(viewId: string): Set<string> {
  const keys = new Set(SHARED);
  if (WORKSPACE_VIEWS.has(viewId) || viewId === "utvikling") {
    ["period", "from", "to", "metrics", "sport", "session", "outcome", "preset", "backtrace", "week"].forEach((key) => keys.add(key));
  }
  if (vocabularyFor(viewId)) {
    keys.add("period");
    keys.add("from");
    keys.add("to");
  }
  if (DATE_VIEWS.has(viewId)) keys.add("date");
  if (viewId === "natt" || viewId === "dogn") {
    keys.add("spor");
    keys.add("sone");
  }
  if (viewId === "rekorder") {
    keys.add("tab");
    keys.add("distance");
  }
  if (viewId === "faktorer") {
    ["x", "y", "days", "activity", "minDistance"].forEach((key) => keys.add(key));
  }
  if (viewId === "formutvikling" || viewId === "fart-puls" || viewId === "puls-fart") {
    ["period", "from", "to", "dateFrom", "dateTo", "targetHr", "speed", "segmentId", "routeId", "distance"].forEach((key) => keys.add(key));
  }
  return keys;
}

export function compatibleViewParams(
  pathname: string,
  viewId: string,
  current?: URLSearchParams | string,
): URLSearchParams {
  const source = new URLSearchParams(typeof current === "string" ? current : current?.toString() || "");
  const next = new URLSearchParams();
  const allowed = allowedKeys(viewId || "oversikt");
  const vocabulary = vocabularyFor(viewId || "oversikt");
  source.forEach((value, key) => {
    if (!value || key === "visning" || !allowed.has(key)) return;
    if (key === "period" && vocabulary) {
      const translated = translatePeriod(value, vocabulary);
      if (translated) next.set("period", translated);
      return;
    }
    next.set(key, value);
  });
  if (viewId && viewId !== "oversikt") next.set("visning", viewId);
  return next;
}

export function areaSwitchHref(areaId: AnalysisAreaId, current?: URLSearchParams | string): string {
  const params = compatibleViewParams(`/analyse/${areaId}`, "oversikt", current);
  params.delete("visning");
  const query = params.toString();
  return query ? `/analyse/${areaId}?${query}` : `/analyse/${areaId}`;
}

