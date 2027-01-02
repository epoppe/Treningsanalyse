"use client";

import { useEffect, useState } from "react";
import { api } from "@/utils/api";

type SleepExtra = {
  status?: string;
  sleep_time_seconds?: number | null;
  nap_time_seconds?: number | null;
  sleep_need_baseline?: number | null;
  sleep_need_actual?: number | null;
  sleep_need_unit_status?: string;
  night_sleep_excludes_naps?: boolean;
  naps?: Array<{ nap_time_seconds?: number | null; source_label?: string }>;
  source?: string;
};

export function SleepExtrasPanel({ date }: { date: string }) {
  const [extra, setExtra] = useState<SleepExtra | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.getGarminPersonalSleepExtras(date).then((payload) => {
      if (!cancelled) setExtra(payload as SleepExtra);
    }).catch(() => {
      if (!cancelled) setExtra({ status: "read_error" });
    });
    return () => {
      cancelled = true;
    };
  }, [date]);

  if (!extra || extra.status === "not_synced") {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-3 text-sm text-slate-600">
        Søvnbehov og lurer er ikke hentet fra Personal API for denne datoen. Nattens søvntid over er uendret.
      </section>
    );
  }

  const naps = extra.naps || [];
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-3 space-y-1 text-sm text-slate-700">
      <h3 className="font-semibold text-slate-900">Søvnbehov og lurer</h3>
      <p>Nattlig søvn: {extra.sleep_time_seconds == null ? "mangler" : `${extra.sleep_time_seconds} s`}. Lurer telles separat.</p>
      <p>Lurer totalt: {extra.nap_time_seconds == null ? "mangler" : `${extra.nap_time_seconds} s`} ({naps.length}).</p>
      <p>
        Søvnbehov: basis {extra.sleep_need_baseline ?? "mangler"}, faktisk {extra.sleep_need_actual ?? "mangler"}.
        Enhet er ikke dokumentert i swagger.
      </p>
      <p>Kilde: {extra.source || "garmin_personal"}. Målt, estimert og manuelt holdes fra hverandre der kilden sier det.</p>
      {naps.map((nap, index) => (
        <p key={`${nap.source_label}-${index}`}>Lur {index + 1}: {nap.nap_time_seconds ?? "mangler"} s, {nap.source_label || "ukjent kilde"}.</p>
      ))}
    </section>
  );
}
