"use client";

import { useState } from "react";
import dynamic from "next/dynamic";

type ViewMode = "reference" | "overlap" | "deviation";

const RoutePreviewLeafletMap = dynamic(() => import("./RoutePreviewLeafletMap"), {
  ssr: false,
  loading: () => <p className="text-sm text-slate-600">Laster kart…</p>,
});

export function RoutePreviewMap({
  reference,
  comparison,
  deviations,
}: {
  reference: number[][];
  comparison?: number[][];
  deviations?: number[];
}) {
  const [mode, setMode] = useState<ViewMode>("overlap");

  return (
    <div>
      <div className="mb-2 flex flex-wrap gap-2">
        {([
          ["reference", "Referanse"],
          ["overlap", "Overlapp"],
          ["deviation", "Avvik"],
        ] as const).map(([value, label]) => (
          <button
            key={value}
            type="button"
            className={`min-h-11 rounded-md border px-3 text-sm ${mode === value ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 text-slate-800"}`}
            onClick={() => setMode(value)}
          >
            {label}
          </button>
        ))}
      </div>
      {reference.length > 1 || (comparison?.length || 0) > 1 ? (
        <RoutePreviewLeafletMap
          reference={reference}
          comparison={comparison}
          deviations={deviations}
          mode={mode}
        />
      ) : (
        <p className="text-sm text-slate-600">Ingen kartgeometri.</p>
      )}
      <p className="mt-2 text-xs text-slate-600">
        Blå linje er referanseruten. Oransje stiplet linje er sammenligningsruten. Start er blå, slutt er mørk.
        Avvik: grønn under 15 m, gul 15–30 m, oransje 30–50 m, rød over 50 m, grå når GPS mangler.
      </p>
    </div>
  );
}
