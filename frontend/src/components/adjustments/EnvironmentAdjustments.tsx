"use client";

import { useEffect, useState } from "react";
import { InfoTooltip } from "@/components/ui/InfoTooltip";

interface Overview {
  temperature_status: string;
  grade_status: string;
  combined_status: string;
  reference_temperature_c: number;
  reference_grade_pct: number;
  warnings: string[];
  coverage: {
    running_activities: number;
    activity_days: number;
    with_temperature: number;
    with_heart_rate: number;
    steady_segments: number;
    with_documented_weather_source: number;
    temperature_speed_activities?: Record<string, number>;
    temperature_sources?: Record<string, number>;
    fit?: {
      with_gps?: number;
      with_altitude?: number;
      with_fit_temperature?: number;
      grade_speed_activities?: Record<string, number>;
    };
    paired_activity_and_fit_temperature?: { median_abs_difference_c?: number; paired_activities?: number } | null;
  };
  model_version: string;
  temperature_profile?: { message?: string | null };
  grade_profile?: { message?: string | null };
}

interface Simulation {
  available: boolean;
  message?: string;
  temperature_effect_bpm?: number;
  grade_effect_bpm?: number;
  combined_effect_bpm?: number;
}

const TABS = ["Oversikt", "Temperatur", "Stigning", "Kombinert modell", "Historisk utvikling", "Modellkvalitet"] as const;

function Matrix({ title, cells }: { title: string; cells?: Record<string, number> }) {
  const entries = Object.entries(cells || {});
  return (
    <div className="mt-3">
      <h3 className="text-sm font-medium text-slate-800">{title}</h3>
      {entries.length === 0 ? <p className="text-sm text-slate-600">Ingen celler med observasjoner.</p> : (
        <ul className="mt-1 grid gap-1 text-sm md:grid-cols-2">
          {entries.map(([key, count]) => (
            <li key={key} className={count < 3 ? "text-slate-500" : "text-slate-800"}>
              {key}: {count} aktiviteter{count < 3 ? " · utilstrekkelig datastøtte" : ""}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function EnvironmentAdjustments() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Oversikt");
  const [overview, setOverview] = useState<Overview | null>(null);
  const [coverage, setCoverage] = useState<Overview["coverage"] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [speed, setSpeed] = useState("12");
  const [temperature, setTemperature] = useState("24");
  const [grade, setGrade] = useState("3");
  const [reference, setReference] = useState("10");
  const [simulation, setSimulation] = useState<Simulation | null>(null);

  useEffect(() => {
    fetch("/api/analysis/adjustments/overview")
      .then((response) => {
        if (!response.ok) throw new Error("Kunne ikke hente justeringsstatus");
        return response.json();
      })
      .then(setOverview)
      .catch((cause: Error) => setError(cause.message));
    fetch("/api/analysis/adjustments/coverage")
      .then((response) => (response.ok ? response.json() : null))
      .then((payload) => {
        if (payload) setCoverage(payload);
      })
      .catch(() => undefined);
  }, []);

  const runSimulation = () => {
    const params = new URLSearchParams({
      speed_kmh: speed,
      temperature_c: temperature,
      grade_pct: grade,
      reference_temperature_c: reference,
    });
    fetch(`/api/analysis/adjustments/simulate?${params.toString()}`)
      .then((response) => response.json())
      .then(setSimulation)
      .catch(() => setSimulation({ available: false, message: "For få sammenlignbare observasjoner til å beregne et pålitelig estimat." }));
  };

  if (error) return <p role="alert" className="text-sm text-rose-800">{error}</p>;
  if (!overview) return <p role="status" className="text-sm text-slate-600">Laster temperatur og terreng…</p>;
  const shown = coverage || overview.coverage;

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4">
      <h2 className="text-lg font-semibold text-slate-900">Temperatur og terreng</h2>
      <p className="mt-1 text-sm text-slate-600">Observerte verdier beholdes. Justering vises bare når modellen er validert.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {TABS.map((item) => (
          <button key={item} type="button" className={`rounded px-2 py-1 text-sm ${tab === item ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setTab(item)}>
            {item}
          </button>
        ))}
      </div>

      {tab === "Oversikt" ? (
        <dl className="mt-3 grid gap-2 text-sm md:grid-cols-2">
          <div>Referansetemperatur: {overview.reference_temperature_c} °C</div>
          <div>Referansestigning: {overview.reference_grade_pct} %</div>
          <div>Temperaturmodell: {overview.temperature_status}</div>
          <div>Stigningsmodell: {overview.grade_status}</div>
          <div>Kombinert modell: {overview.combined_status}</div>
          <div>Modellversjon: {overview.model_version}</div>
          <div>Løpeaktiviteter: {shown.running_activities}</div>
          <div>Aktivitetsdager: {shown.activity_days}</div>
          <div>Aktiviteter med puls: {shown.with_heart_rate}</div>
          <div>Aktiviteter med temperatur: {shown.with_temperature}</div>
          <div>Stabile segmenter: {shown.steady_segments}</div>
          <div>GPS-aktiviteter: {shown.fit?.with_gps ?? "–"}</div>
        </dl>
      ) : null}

      {tab === "Temperatur" ? (
        <div className="mt-3 text-sm text-slate-700">
          <p>
            Temperaturfølsomhet <InfoTooltip metric="adjustment_temperature_sensitivity" /> vises bare for hastigheter og temperaturer med felles datastøtte.
            {overview.temperature_status !== "VALIDATED" ? " Modellen er ikke godkjent for korreksjon." : ""}
          </p>
          <p className="mt-2">{overview.temperature_profile?.message}</p>
          <p className="mt-2">Kilder: {shown.temperature_sources ? Object.entries(shown.temperature_sources).map(([key, count]) => `${key}: ${count}`).join(", ") : "–"}</p>
          <Matrix title="Temperatur × hastighet" cells={shown.temperature_speed_activities} />
        </div>
      ) : null}

      {tab === "Stigning" ? (
        <div className="mt-3 text-sm text-slate-700">
          <p>
            Terrengjustert puls <InfoTooltip metric="adjustment_grade_hr" /> bruker eksisterende stigningsmodell. Motbakke og utforbakke vurderes separat.
            {overview.grade_status !== "VALIDATED" ? " Modellen er ikke godkjent for korreksjon." : ""}
          </p>
          <p className="mt-2">{overview.grade_profile?.message}</p>
          <Matrix title="Stigning × hastighet" cells={shown.fit?.grade_speed_activities} />
        </div>
      ) : null}

      {tab === "Kombinert modell" ? (
        <div className="mt-3 text-sm text-slate-700">
          <p>
            Kombinert justert puls <InfoTooltip metric="adjustment_combined_hr" /> summerer ikke overlappende effekter ukritisk.
            Celler uten felles datastøtte for temperatur, stigning og hastighet står som utilgjengelige.
          </p>
          <Matrix title="Temperatur × hastighet" cells={shown.temperature_speed_activities} />
        </div>
      ) : null}

      {tab === "Historisk utvikling" ? (
        <p className="mt-3 text-sm text-slate-700">
          Historisk form vises observert inntil en validert modell kan brukes retrospektivt. Justert utvikling blandes ikke med observert utvikling.
          Retrospektiv og as-of-dato holdes adskilt.
        </p>
      ) : null}

      {tab === "Modellkvalitet" ? (
        <div className="mt-3 space-y-1 text-sm text-slate-700">
          <p>Modellfeil <InfoTooltip metric="adjustment_model_error" /> rapporteres bare etter kronologisk validering.</p>
          <p>Gyldighetsområde <InfoTooltip metric="adjustment_valid_domain" />.</p>
          <p>Datadekning <InfoTooltip metric="adjustment_coverage" />.</p>
          <p>Dokumentert værkilde: {shown.with_documented_weather_source}</p>
          <p>FIT-temperatur: {shown.fit?.with_fit_temperature ?? "–"} aktiviteter</p>
          <p>Høydeprofil: {shown.fit?.with_altitude ?? "–"} aktiviteter</p>
          {shown.paired_activity_and_fit_temperature ? (
            <p>
              Parret aktivitet- og FIT-temperatur: {shown.paired_activity_and_fit_temperature.paired_activities} aktiviteter,
              median absolutt avvik {shown.paired_activity_and_fit_temperature.median_abs_difference_c?.toFixed(1)} °C.
            </p>
          ) : null}
        </div>
      ) : null}

      <ul className="mt-3 list-disc pl-5 text-sm text-amber-900">
        {overview.warnings.map((warning) => <li key={warning}>{warning}</li>)}
      </ul>

      <div className="mt-4 grid gap-2 text-sm md:grid-cols-4">
        <label>Hastighet km/t<input className="mt-1 w-full rounded border px-2 py-1" value={speed} onChange={(event) => setSpeed(event.target.value)} /></label>
        <label>Temperatur °C<input className="mt-1 w-full rounded border px-2 py-1" value={temperature} onChange={(event) => setTemperature(event.target.value)} /></label>
        <label>Stigning %<input className="mt-1 w-full rounded border px-2 py-1" value={grade} onChange={(event) => setGrade(event.target.value)} /></label>
        <label>Referanse °C
          <select className="mt-1 w-full rounded border px-2 py-1" value={reference} onChange={(event) => setReference(event.target.value)}>
            <option value="5">5 °C</option>
            <option value="10">10 °C</option>
            <option value="15">15 °C</option>
            <option value="20">20 °C</option>
          </select>
        </label>
      </div>
      <button type="button" className="mt-2 rounded bg-slate-900 px-3 py-1.5 text-sm text-white" onClick={runSimulation}>Beregn</button>
      {simulation ? (
        <p className="mt-2 text-sm text-slate-700">
          {simulation.available
            ? `Temperatureffekt ${simulation.temperature_effect_bpm?.toFixed(1)} slag. Terrengeffekt ${simulation.grade_effect_bpm?.toFixed(1)} slag.`
            : simulation.message}
        </p>
      ) : null}
    </section>
  );
}

export function ActivityAdjustmentNote({ activityId }: { activityId: string }) {
  const [text, setText] = useState("Laster justeringsstatus…");
  useEffect(() => {
    fetch(`/api/activities/${activityId}/adjustments`)
      .then((response) => response.json())
      .then((payload) => {
        const reasons = Array.isArray(payload.exclusion_reasons) ? payload.exclusion_reasons.join(", ") : "";
        setText(payload.adjusted_value == null ? `Observert puls er bevart. Justering er ikke tilgjengelig${reasons ? `: ${reasons}` : "."}` : `Justert puls ${payload.adjusted_value}`);
      })
      .catch(() => setText("Justeringsstatus kunne ikke hentes."));
  }, [activityId]);
  return <p className="text-sm text-slate-600">{text} <InfoTooltip metric="adjustment_temperature_hr" /></p>;
}
