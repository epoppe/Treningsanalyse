import type { ThresholdTimePayload } from "@/types/thresholdTime";

export async function fetchThresholdTime(activityId: string): Promise<ThresholdTimePayload> {
  const response = await fetch(`/api/activities/${encodeURIComponent(activityId)}/threshold-time`, {
    cache: "no-store",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    let detail = "";
    try {
      const body = (await response.json()) as { detail?: string };
      detail = typeof body.detail === "string" ? body.detail : "";
    } catch {
      detail = "";
    }
    throw new Error(detail || `Kunne ikke hente tid nær terskelpuls (${response.status}).`);
  }
  return response.json() as Promise<ThresholdTimePayload>;
}
