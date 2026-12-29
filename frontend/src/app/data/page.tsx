import Link from "next/link";
import { BackupPanel } from "@/components/backup/BackupPanel";

export default function DataPage() {
  return (
    <div className="space-y-4">
      <header className="space-y-1">
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Data</p>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Er datagrunnlaget oppdatert og pålitelig?</h1>
        <p className="text-sm text-slate-600">Synkronisering, dekning og eksisterende tekniske verktøy.</p>
      </header>
      <div className="grid gap-3 md:grid-cols-2">
        <Link href="/data/kvalitet" className="rounded-xl border border-slate-200 bg-white px-4 py-4">
          <h2 className="text-lg font-semibold text-slate-900">Datakvalitet</h2>
          <p className="mt-1 text-sm text-slate-600">Dekning, avvik og hvilke analyser som har nok grunnlag.</p>
        </Link>
        <Link href="/synkronisering" className="rounded-xl border border-slate-200 bg-white px-4 py-4">
          <h2 className="text-lg font-semibold text-slate-900">Synkronisering</h2>
          <p className="mt-1 text-sm text-slate-600">Hent data og se historisk Garmin-dekning.</p>
        </Link>
      </div>
      <BackupPanel />
    </div>
  );
}
