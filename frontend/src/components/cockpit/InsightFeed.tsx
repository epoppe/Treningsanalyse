"use client";

import Link from "next/link";
import type { HighlightsPayload } from "@/types/analysis";
import { trendLabel } from "./cockpitUtils";

const METRIC_LABELS: Record<string, string> = {
  ctl: "Langsiktig belastning",
  "easy run efficiency": "Effektivitet på rolige løp",
  "hrv rmssd": "Nattlig HRV",
  consistency: "Jevnhet",
};

const EVIDENCE_LABELS: Record<string, string> = {
  strong: "Flere lagrede observasjoner",
  supported: "Noe lagret støtte",
  emerging: "Begrenset lagret støtte",
  moderate: "Noe lagret støtte",
  weak: "Begrenset lagret støtte",
  insufficient: "For lite grunnlag",
  uncertain: "Usikkert grunnlag",
};

export function InsightFeed({ data }: { data?: HighlightsPayload }) {
  const items = data?.highlights?.slice(0, 4) || [];
  if (!items.length) return null;

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-4 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
            Utvikling
          </p>
          <h2 className="mt-1 text-lg font-semibold text-slate-900">Dette skjer i dataene</h2>
        </div>
        <Link href="/analyse/form" className="text-xs font-medium text-slate-900 underline">
          Åpne analyse
        </Link>
      </div>
      <ul className="mt-3 space-y-2">
        {items.map((item) => (
          <li
            key={`${item.metric}-${item.type}`}
            className="rounded-lg border border-slate-100 px-3 py-2 text-sm"
          >
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium text-slate-900">
                {METRIC_LABELS[item.metric || ""] || (item.metric || "Metrikk").replace(/_/g, " ")}
              </span>
              {item.direction ? (
                <span className="text-xs text-slate-600">{trendLabel(item.direction)}</span>
              ) : null}
              <span className="text-[10px] font-medium text-slate-500">
                {EVIDENCE_LABELS[item.evidence || "insufficient"] || "Heuristisk støtte"}
              </span>
            </div>
            <p className="mt-1 text-xs text-slate-600">
              Dette er et observert mønster i lagrede data, ikke en treningsordre.
            </p>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-[10px] text-slate-500">
        Utviklingssignalene er utforskende og styrer ikke dagens anbefaling alene.
      </p>
    </section>
  );
}
