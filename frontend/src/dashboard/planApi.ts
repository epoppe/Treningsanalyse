import type { PlanDashboardPayload } from "@/types/plan";

async function getJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, { headers: { Accept: "application/json" }, signal });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const planApi = {
  plan: (date?: string, mesocycleWeeks = 5, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    if (date) params.set("target_date", date);
    params.set("mesocycle_weeks", String(mesocycleWeeks));
    const q = params.toString();
    return getJson<PlanDashboardPayload>(`/api/dashboard/plan${q ? `?${q}` : ""}`, signal);
  },
  retry: (date?: string, mesocycleWeeks = 5) => {
    const params = new URLSearchParams();
    if (date) params.set("target_date", date);
    params.set("mesocycle_weeks", String(mesocycleWeeks));
    return fetch(`/api/dashboard/plan/retry?${params.toString()}`, { method: "POST" }).then(async (res) => {
      if (!res.ok) throw new Error("Kunne ikke oppdatere planen.");
      return res.json() as Promise<PlanDashboardPayload>;
    });
  },
};
