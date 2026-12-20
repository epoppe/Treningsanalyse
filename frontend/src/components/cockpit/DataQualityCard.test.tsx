import { fireEvent, render, screen } from "@testing-library/react";
import type { DataQualityOverview } from "@/types/today";
import { DataQualityCard } from "./DataQualityCard";

const overview: DataQualityOverview = {
  start: "2026-08-01",
  end: "2026-08-28",
  window_days: 28,
  activity: {
    count: 0, active_days: 0, confirmed_empty_days: 27, unverified_dates: ["2026-08-28"],
    latest: null, with_hr: 0, with_details: 0, with_load: 0,
  },
  health: [
    { key: "hrv", label: "HRV", days: 0, latest: null },
    { key: "sleep", label: "Søvn", days: 17, latest: "2026-08-24" },
  ],
  latest_sync: null,
  derived: { status: "fresh", skipped_count: 0, timed_out_count: 0, snapshot_incomplete: false },
};

describe("Datakvalitet", () => {
  it("skiller ubekreftede dager fra bekreftede dager uten økt", () => {
    render(<DataQualityCard overview={overview} />);
    expect(screen.getByText(/Ingen kjent importstatus/).textContent).toMatchInlineSnapshot(
      `" · Ingen kjent importstatus · 1 ubekreftet dag"`,
    );
    fireEvent.click(screen.getByText("Datakvalitet"));
    expect(screen.getByText(/Bekreftet uten økt: 27/)).toBeVisible();
    expect(screen.getByText(/17 av 28 dager/)).toBeVisible();
    expect(screen.getByText("Mangler i perioden")).toBeVisible();
    expect(screen.queryByText(/belastning \(TSS/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByText(/ikke nødvendigvis hviledager/));
    expect(screen.getByText(/^28\. aug/)).toBeVisible();
  });

  it("viser mislykket grunnimport uten ny aktivitet og lokal tid i Oslo", () => {
    render(<DataQualityCard overview={{
      ...overview,
      latest_sync: {
        job_type: "new_activities_sync", at: "2026-08-27T22:15:00+00:00",
        status: "failed", sync_status: "PARTIAL_SUCCESS", error_category: "network",
        message: "Kunne ikke hente alle øktene.",
      },
    }} />);
    expect(screen.getByText(/Delvis importert/)).toBeVisible();
    fireEvent.click(screen.getByText("Datakvalitet"));
    expect(screen.getByText(/Siste aktivitetssynk.*28\. aug.*00:15.*Oslo/)).toBeVisible();
    expect(screen.getByText("Kunne ikke hente alle øktene.")).toBeVisible();
    expect(screen.getByRole("link")).toHaveAttribute("href", "/synkronisering");
  });

  it("holder vellykket import og ufullstendige beregninger fra hverandre", () => {
    render(<DataQualityCard overview={{
      ...overview,
      latest_sync: {
        job_type: "full_sync", at: null, status: "completed", sync_status: "PARTIAL_SUCCESS",
        error_category: null, message: null,
      },
      activity: { ...overview.activity, count: 2, active_days: 1, unverified_dates: [], with_load: 1 },
      derived: { status: "incomplete", skipped_count: 2, timed_out_count: 1, snapshot_incomplete: true },
    }} />);
    expect(screen.getByText(/Import fullført · Ufullstendige beregninger/)).toBeVisible();
    fireEvent.click(screen.getByText("Datakvalitet"));
    expect(screen.getByText(/2 \(herav 1 med tidsavbrudd\).*ikke oppdatert/)).toBeVisible();
    expect(screen.getByText(/Av 2 økter.*1 belastning/)).toBeVisible();
  });
});
