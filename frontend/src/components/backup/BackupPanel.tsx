"use client";

import { useEffect, useState } from "react";
import { api } from "@/utils/api";

interface BackupStatus {
  status_label?: string;
  stale?: boolean;
  same_storage_as_data?: boolean | null;
  same_disk_warning?: string | null;
  backup_dir?: string;
  retention?: number;
  created?: boolean;
  integrity_checked?: boolean;
  restore_tested?: boolean;
  latest?: {
    backup_id?: string;
    created_at?: string;
    total_bytes?: number;
    verification_status?: string;
    schema_revision?: string;
  } | null;
  latest_verified_restore?: {
    backup_id?: string;
    restore_tested_at?: string;
  } | null;
}

function formatBytes(value?: number) {
  if (!value) return "ukjent størrelse";
  if (value < 1024 * 1024) return `${Math.round(value / 1024)} kB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

export function BackupPanel() {
  const [status, setStatus] = useState<BackupStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<{
    backup_id?: string;
    created_at?: string;
    schema_revision?: string;
    current_schema?: string;
    replaces?: string[];
    newer_data_at_risk?: string[];
    compatible?: boolean;
  } | null>(null);

  const load = async () => {
    try {
      const next = await api.getBackupStatus();
      setStatus(next);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Kunne ikke hente backupstatus.");
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const run = async (action: "backup" | "verify" | "preview") => {
    setBusy(true);
    setError(null);
    try {
      if (action === "backup") {
        await api.runBackup();
      } else if (action === "verify" && status?.latest?.backup_id) {
        await api.verifyBackup(status.latest.backup_id);
      } else if (action === "preview" && status?.latest?.backup_id) {
        setPreview(await api.previewRestore(status.latest.backup_id));
      }
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Handlingen feilet.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-4">
      <h2 className="text-lg font-semibold text-slate-900">Backup</h2>
      <p className="mt-1 text-sm text-slate-600">
        Lokal kopi av database og nødvendige kildefiler. En opprettet fil er ikke det samme som en testet gjenoppretting.
      </p>
      {status ? (
        <dl className="mt-3 grid gap-2 text-sm text-slate-700 sm:grid-cols-2">
          <div>
            <dt className="text-xs uppercase tracking-wide text-slate-500">Status</dt>
            <dd className="font-medium">{status.status_label || "Ukjent"}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-slate-500">Siste vellykkede backup</dt>
            <dd className="font-medium">{status.latest?.created_at || "Ingen"}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-slate-500">Siste verifiserte gjenopprettingstest</dt>
            <dd className="font-medium">{status.latest_verified_restore?.restore_tested_at || "Ikke testet"}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-slate-500">Størrelse og retensjon</dt>
            <dd className="font-medium">
              {formatBytes(status.latest?.total_bytes)} · beholder {status.retention ?? 7}
            </dd>
          </div>
          <div className="sm:col-span-2">
            <dt className="text-xs uppercase tracking-wide text-slate-500">Backupmål</dt>
            <dd className="font-medium">{status.backup_dir}</dd>
            {status.same_disk_warning ? <p className="mt-1 text-xs text-amber-800">{status.same_disk_warning}</p> : null}
            {status.same_storage_as_data === false ? (
              <p className="mt-1 text-xs text-slate-600">Backupmålet ligger på en annen lagringsenhet enn dataene.</p>
            ) : null}
          </div>
          {status.stale ? <p className="sm:col-span-2 text-sm text-amber-800">Backupen er utdatert eller mangler.</p> : null}
          <p className="sm:col-span-2 text-xs text-slate-500">
            Opprettet: {status.created ? "ja" : "nei"} · Filintegritet kontrollert: {status.integrity_checked ? "ja" : "nei"} · Gjenoppretting testet: {status.restore_tested ? "ja" : "nei"}
          </p>
        </dl>
      ) : null}
      {error ? <p className="mt-2 text-sm text-red-700">{error}</p> : null}
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="button"
          className="rounded-md bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          disabled={busy}
          onClick={() => void run("backup")}
        >
          Ta backup nå
        </button>
        <button
          type="button"
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm disabled:opacity-50"
          disabled={busy || !status?.latest?.backup_id}
          onClick={() => void run("verify")}
        >
          Kontroller gjenoppretting
        </button>
        <button
          type="button"
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm disabled:opacity-50"
          disabled={busy || !status?.latest?.backup_id}
          onClick={() => void run("preview")}
        >
          Forhåndsvis gjenoppretting
        </button>
      </div>
      {preview ? (
        <div className="mt-3 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-slate-700">
          <p className="font-medium">Forhåndsvisning, uten å erstatte aktive data</p>
          <p>Backup: {preview.backup_id}</p>
          <p>Tidspunkt: {preview.created_at || "ukjent"}</p>
          <p>Skjema: {preview.schema_revision || "ukjent"} · gjeldende {preview.current_schema || "ukjent"}</p>
          <p>Erstatter: {(preview.replaces || []).join(", ")}</p>
          {(preview.newer_data_at_risk || []).map((item) => (
            <p key={item}>{item}</p>
          ))}
          <p>{preview.compatible ? "Skjemaet er kompatibelt." : "Skjemaet er ikke kompatibelt."}</p>
          <p>Faktisk gjenoppretting krever egen bekreftelse og kjøres ikke her.</p>
        </div>
      ) : null}
    </section>
  );
}
