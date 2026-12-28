import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AnalysisBasisPanel } from "./AnalysisBasisPanel";
import { api } from "@/utils/api";

jest.mock("@/utils/api", () => ({
  api: {
    getAnalysisBasis: jest.fn(),
    previewDataRepair: jest.fn(),
    startDataRepair: jest.fn(),
    getDataRepairStatus: jest.fn(),
  },
}));

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AnalysisBasisPanel analysis="hrv" startDate="2026-11-01" endDate="2026-11-07" />
    </QueryClientProvider>,
  );
}

describe("AnalysisBasisPanel", () => {
  it("viser konkret mangel og henter ikke på nytt ved for tynt statistisk grunnlag", async () => {
    (api.getAnalysisBasis as jest.Mock).mockResolvedValue({
      analysis: "form",
      period: { start: "2026-11-01", end: "2026-11-07" },
      denominator_rule: "Løpeøkter",
      source_status: "available",
      calculation_status: "available",
      evidence_status: "insufficient_sample",
      headline: "Bare 4 økter oppfyller kravene til sammenlignbar fart.",
      meaning: "For få sammenlignbare økter.",
      checked_at: "2026-12-28T12:00:00",
      active_job_id: null,
      items: [],
      action: { kind: "explain", label: "Se hvorfor data ikke kan brukes", repair: null },
      details_href: "/data/kvalitet",
    });
    renderPanel();
    expect(await screen.findByText("Bare 4 økter oppfyller kravene til sammenlignbar fart.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hent manglende data" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Se hvorfor data ikke kan brukes" })).toBeInTheDocument();
  });

  it("fryser forhåndsvisningen og viser sluttresultat med resterende hull", async () => {
    (api.getAnalysisBasis as jest.Mock).mockResolvedValue({
      analysis: "hrv",
      period: { start: "2026-11-01", end: "2026-11-07" },
      denominator_rule: "Netter",
      source_status: "not_synced",
      calculation_status: "available",
      evidence_status: "unknown",
      headline: "Daglig HRV finnes for 2 av 7 netter.",
      meaning: "HRV-grafen bruker daglige verdier.",
      checked_at: "2026-12-28T12:00:00",
      active_job_id: null,
      items: [{ id: "hrv_aggregate", label: "Daglig HRV", status: "partial", available: 2, expected: 7, optional: false, detail: "Daglig HRV finnes for 2 av 7 netter.", denominator_rule: "Netter" }],
      action: {
        kind: "fetch",
        label: "Hent manglende data",
        repair: { start_date: "2026-11-01", end_date: "2026-11-07", metric_ids: ["health.hrv_night"], allow_garmin: true, recalculate: true },
      },
      details_href: "/data/kvalitet",
    });
    (api.previewDataRepair as jest.Mock).mockResolvedValue({
      preview_fingerprint: "abc",
      locally_repairable: 0,
      estimated_garmin_calls: 2,
    });
    (api.startDataRepair as jest.Mock).mockResolvedValue({ job_id: "job-1" });
    (api.getDataRepairStatus as jest.Mock).mockResolvedValue({
      status: "completed",
      summary: { text: "2 verdier ble hentet fra Garmin. 2 mangler fortsatt i den valgte reparasjonen.", fully_covered: false },
    });
    renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: "Hent manglende data" }));
    expect(await screen.findByText("Bekreftet periode: 2026-11-01–2026-11-07.")).toBeInTheDocument();
    expect(screen.getByText("Datatyper: HRV.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Start reparasjon" }));
    expect(api.startDataRepair).toHaveBeenCalledWith(expect.objectContaining({ preview_fingerprint: "abc", start_date: "2026-11-01" }));
    expect(await screen.findByText(/2 mangler fortsatt/)).toBeInTheDocument();
    expect(screen.queryByText("Alt oppdatert")).not.toBeInTheDocument();
  });
});
