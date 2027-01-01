import { fireEvent, render, screen } from "@testing-library/react";
import type { DataQualityOverview } from "@/types/today";
import { DataQualityCard } from "./DataQualityCard";

const overview: DataQualityOverview = {
  start: "2026-08-01",
  end: "2026-08-28",
  window_days: 28,
  activity: {
    count: 0, active_days: 0, confirmed_empty_days: 27, unverified_dates: ["2026-08-28"],
    latest: null, with_hr: 0, with_load: 0,
  },
  sources: [
    {
      key: "hrv", label: "HRV", origin: "measured", status: "missing", last_success_at: null,
      coverage: { 7: { present: 0, expected: 7 }, 28: { present: 0, expected: 28 }, 90: { present: 0, expected: 90 } },
    },
    {
      key: "sleep", label: "Søvn", origin: "measured", status: "ok", age_days: 4,
      last_success_at: "2026-08-24T07:15:00+00:00",
      coverage: { 7: { present: 2, expected: 7 }, 28: { present: 17, expected: 28 }, 90: { present: 56, expected: 90 } },
    },
  ],
  calculations: [],
  retry: {
    pending: 0, quarantined: 0, missing_data: 0, next_retry_at: null,
    snapshot_status: null, snapshot_next_retry_at: null,
  },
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
    for (const count of ["2/7", "17/28", "56/90"]) {
      expect(screen.getByText(count)).toBeVisible();
    }
    expect(screen.getByText(/Målt · 4 dager/)).toBeVisible();
    expect(screen.getByText(/Mangler/)).toBeVisible();
    expect(screen.getByText(/24\. aug.*09:15/)).toBeVisible();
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
      retry: {
        ...overview.retry, pending: 3, quarantined: 1, missing_data: 2,
        next_retry_at: "2026-08-28T18:15:00+00:00", snapshot_status: "failed",
      },
      calculations: [{
        key: "critical_speed", label: "Kritisk fart", status: "stale", origin: "estimated",
        age_days: 65, last_success_at: "2026-06-24T15:00:00Z",
      }],
    }} />);
    expect(screen.getByText(/Grunnimport fullført med mangler · Ufullstendige beregninger/)).toBeVisible();
    fireEvent.click(screen.getByText("Datakvalitet"));
    expect(screen.getByText(/2 \(herav 1 med tidsavbrudd\).*ikke oppdatert/)).toBeVisible();
    expect(screen.getByText(/Av 2 økter.*1 lagret belastning/)).toBeVisible();
    expect(screen.getByText(/3 venter på nytt forsøk.*20:15.*1 krever manuelt/)).toBeVisible();
    expect(screen.getByText(/2 venter på grunndata/)).toBeVisible();
    expect(screen.getByText(/prestasjonstall feilet/)).toBeVisible();
    fireEvent.click(screen.getByText(/Siste vellykkede beregning/));
    expect(screen.getByText(/Kritisk fart/)).toBeVisible();
    expect(screen.getByText(/· Foreldet$/)).toBeVisible();
  });
});
