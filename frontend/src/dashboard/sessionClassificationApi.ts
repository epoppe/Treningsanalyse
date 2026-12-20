import type { SessionClassificationPayload } from "@/types/sessionClassification";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    cache: "no-store",
    headers: { Accept: "application/json", ...(init?.headers || {}) },
  });
  if (!res.ok) {
    let detail = "";
    try {
      const body = (await res.json()) as { detail?: string };
      detail = typeof body.detail === "string" ? body.detail : "";
    } catch {
      detail = "";
    }
    if (res.status === 409) {
      throw new Error("Klassifiseringen er endret siden siden ble åpnet. Last inn på nytt før du lagrer.");
    }
    if (res.status === 422) {
      throw new Error(detail || "Vurderingen kunne ikke lagres.");
    }
    throw new Error(detail || `Kunne ikke lagre vurderingen (${res.status}).`);
  }
  return res.json() as Promise<T>;
}

export const sessionClassificationApi = {
  get: (activityId: string) =>
    request<SessionClassificationPayload>(
      `/api/activities/${encodeURIComponent(activityId)}/classification`,
    ),
  save: (
    activityId: string,
    body: {
      decision: "confirm" | "correct";
      session_type?: string;
      expected_automatic_session_type: string;
      expected_classifier_version: string;
    },
  ) =>
    request<SessionClassificationPayload>(
      `/api/activities/${encodeURIComponent(activityId)}/classification`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      },
    ),
  reset: (activityId: string) =>
    request<SessionClassificationPayload>(
      `/api/activities/${encodeURIComponent(activityId)}/classification`,
      { method: "DELETE" },
    ),
};
