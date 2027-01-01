"use client";

import { FormEvent, useEffect, useState } from "react";
import { todayApi } from "@/dashboard/todayApi";
import type { DayCheckPayload } from "@/types/today";
import { formatDateTimeNb } from "@/utils/displayFormat";

export function DayCheckForm({
  existing,
  onSaved,
}: {
  existing?: DayCheckPayload | null;
  onSaved: () => void;
}) {
  const [surplus, setSurplus] = useState("");
  const [legs, setLegs] = useState("");
  const [pain, setPain] = useState("");
  const [illness, setIllness] = useState("");
  const [minutes, setMinutes] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!existing) return;
    setSurplus(existing.surplus == null ? "" : String(existing.surplus));
    setLegs(existing.legs || "");
    setPain(existing.pain == null ? "" : String(existing.pain));
    setIllness(existing.illness == null ? "" : existing.illness ? "yes" : "no");
    setMinutes(existing.available_minutes == null ? "" : String(existing.available_minutes));
  }, [existing]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setStatus(null);
    try {
      await todayApi.saveCheck({
        surplus: surplus === "" ? null : Number(surplus),
        legs: legs || null,
        pain: pain === "" ? null : Number(pain),
        illness: illness === "" ? null : illness === "yes",
        available_minutes: minutes === "" ? null : Number(minutes),
      });
      setStatus("Dagsjekken er lagret. Rådet vurderes på nytt.");
      onSaved();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Kunne ikke lagre dagsjekken.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
      <h2 className="text-sm font-semibold text-slate-900">Dagsjekk</h2>
      <p className="mt-1 text-sm text-slate-600">Valgfri. Tomme felt betyr ukjent.</p>
      {existing?.recorded_at ? (
        <p className="mt-1 text-xs text-slate-500">Sist registrert {formatDateTimeNb(existing.recorded_at)}</p>
      ) : null}
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="text-sm text-slate-700">
          Opplevd overskudd
          <select className="mt-1 w-full rounded border border-slate-300 px-2 py-1" value={surplus} onChange={(e) => setSurplus(e.target.value)}>
            <option value="">Ukjent</option>
            {[1, 2, 3, 4, 5].map((value) => <option key={value} value={value}>{value} av 5</option>)}
          </select>
        </label>
        <label className="text-sm text-slate-700">
          Beina
          <select className="mt-1 w-full rounded border border-slate-300 px-2 py-1" value={legs} onChange={(e) => setLegs(e.target.value)}>
            <option value="">Ukjent</option>
            <option value="fresh">Friske</option>
            <option value="normal">Vanlige</option>
            <option value="heavy">Tunge eller støle</option>
          </select>
        </label>
        <label className="text-sm text-slate-700">
          Smerte, 0–10
          <input className="mt-1 w-full rounded border border-slate-300 px-2 py-1" inputMode="numeric" value={pain} onChange={(e) => setPain(e.target.value)} />
        </label>
        <label className="text-sm text-slate-700">
          Sykdomsfølelse
          <select className="mt-1 w-full rounded border border-slate-300 px-2 py-1" value={illness} onChange={(e) => setIllness(e.target.value)}>
            <option value="">Ukjent</option>
            <option value="no">Nei</option>
            <option value="yes">Ja</option>
          </select>
        </label>
        <label className="text-sm text-slate-700">
          Tilgjengelig tid, minutter
          <input className="mt-1 w-full rounded border border-slate-300 px-2 py-1" inputMode="numeric" value={minutes} onChange={(e) => setMinutes(e.target.value)} />
        </label>
      </div>
      <button
        type="submit"
        disabled={busy}
        className="mt-3 rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white disabled:opacity-60"
      >
        Lagre dagsjekk
      </button>
      {status ? <p className="mt-2 text-sm text-slate-700" role="status">{status}</p> : null}
    </form>
  );
}
