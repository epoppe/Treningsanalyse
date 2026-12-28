"use client";

import { useEffect, useState } from "react";
import { api } from "@/utils/api";

type StatusResponse = {
  configured?: boolean;
  production_provider?: string;
  live_verified?: boolean;
};

type ZoneRow = {
  sport: string;
  training_method?: string | null;
  zone_floors?: Array<number | null>;
  unit_status?: string;
  source?: string;
};

type ZonePayload = {
  zones?: ZoneRow[];
  app_reference?: {
    lactate_threshold_heart_rate?: number | null;
    observed_at?: string | null;
    note?: string;
  };
};

function isoDate(value: Date): string {
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, "0");
  const day = String(value.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function GarminPersonalPanel() {
  const [status, setStatus] = useState<StatusResponse | null>(null);
  const [zones, setZones] = useState<ZoneRow[]>([]);
  const [appThreshold, setAppThreshold] = useState<number | null>(null);
  const [zoneNote, setZoneNote] = useState("");
  const [weights, setWeights] = useState<Array<{ calendar_date: string; weight_kg: number | null; measured_at_utc: string | null }>>([]);
  const [report, setReport] = useState<string>("");
  const [error, setError] = useState("");
  const [trainingDate, setTrainingDate] = useState("");
  const [restDate, setRestDate] = useState("");
  const [overnightDate, setOvernightDate] = useState("");
  const [olderDate, setOlderDate] = useState("");
  const [activityId, setActivityId] = useState("");

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      api.getGarminPersonalStatus(),
      api.getGarminPersonalZones(),
      api.getGarminPersonalWeight(
      isoDate(new Date(Date.now() - 364 * 24 * 60 * 60 * 1000)),
      isoDate(new Date()),
    ),
    ]).then(([statusPayload, zonePayload, weightPayload]) => {
      if (cancelled) return;
      const zonesPayload = zonePayload as ZonePayload;
      setStatus(statusPayload as StatusResponse);
      setZones(zonesPayload.zones || []);
      setAppThreshold(zonesPayload.app_reference?.lactate_threshold_heart_rate ?? null);
      setZoneNote(zonesPayload.app_reference?.note || "");
      setWeights(((weightPayload as { measurements?: typeof weights }).measurements) || []);
    }).catch(() => {
      if (!cancelled) setError("Kunne ikke lese lokal Personal API-status.");
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const runCompare = async () => {
    setError("");
    setReport("");
    try {
      const payload = await api.compareGarminPersonal({
        training_date: trainingDate,
        rest_date: restDate,
        overnight_date: overnightDate,
        older_date: olderDate || undefined,
        activity_id: activityId || undefined,
      });
      setReport(JSON.stringify(payload, null, 2));
    } catch {
      setError("Sammenligningen kunne ikke kjøres.");
    }
  };

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
      <h2 className="text-lg font-semibold text-slate-900">Garmin Personal API</h2>
      <p className="text-sm text-slate-600">
        Produksjonsdata skrives fortsatt av garminconnect. Sammenligning og import starter bare når du ber om det, og vanlig visning leser lokale data.
      </p>
      <p className="text-sm text-slate-700">
        Nøkkel konfigurert: {status?.configured ? "ja" : "nei"}. Live-verifisert: {status?.live_verified ? "ja" : "nei"}.
        Produksjonskilde: {status?.production_provider || "garminconnect"}.
      </p>
      {error ? <p className="text-sm text-red-700">{error}</p> : null}

      <div>
        <h3 className="text-sm font-semibold">Lagrede pulssoner</h3>
        <p className="text-sm text-slate-600">
          Appens siste terskelpuls: {appThreshold == null ? "mangler" : `${appThreshold} slag/min`}.
          {zoneNote ? ` ${zoneNote}` : " Appens soner overskrives ikke."}
        </p>
        {zones.length === 0 ? (
          <p className="text-sm text-slate-600">Ingen Personal API-soner er lagret. Appens egne soner er uendret.</p>
        ) : (
          <ul className="text-sm text-slate-700">
            {zones.map((zone) => (
              <li key={zone.sport}>
                {zone.sport}: {(zone.zone_floors || []).map((floor) => floor ?? "–").join(" / ")}
                {zone.training_method ? ` (${zone.training_method})` : ""}. Gjelder ikke historiske økter.
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h3 className="text-sm font-semibold">Vekt som kontekst</h3>
        {weights.length === 0 ? (
          <p className="text-sm text-slate-600">Ingen Personal API-vekt er lagret. Prestasjonsberegninger bruker ikke denne kilden.</p>
        ) : (
          <ul className="text-sm text-slate-700">
            {weights.map((row) => (
              <li key={`${row.calendar_date}-${row.measured_at_utc || "ukjent"}`}>
                {row.calendar_date}: {row.weight_kg == null ? "mangler" : `${row.weight_kg} kg`}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="grid gap-2 md:grid-cols-2">
        <label className="text-sm">Treningsdag<input className="mt-1 w-full rounded border px-2 py-1" type="date" value={trainingDate} onChange={(event) => setTrainingDate(event.target.value)} /></label>
        <label className="text-sm">Hviledag<input className="mt-1 w-full rounded border px-2 py-1" type="date" value={restDate} onChange={(event) => setRestDate(event.target.value)} /></label>
        <label className="text-sm">Natt over midnatt<input className="mt-1 w-full rounded border px-2 py-1" type="date" value={overnightDate} onChange={(event) => setOvernightDate(event.target.value)} /></label>
        <label className="text-sm">Eldre dato<input className="mt-1 w-full rounded border px-2 py-1" type="date" value={olderDate} onChange={(event) => setOlderDate(event.target.value)} /></label>
        <label className="text-sm">Aktivitets-ID<input className="mt-1 w-full rounded border px-2 py-1" value={activityId} onChange={(event) => setActivityId(event.target.value)} /></label>
      </div>
      <button type="button" className="rounded border px-3 py-2 text-sm" onClick={runCompare} disabled={!trainingDate || !restDate || !overnightDate}>
        Sammenlign uten å lagre
      </button>
      {report ? <pre className="max-h-80 overflow-auto rounded bg-slate-50 p-2 text-xs">{report}</pre> : null}
    </section>
  );
}
