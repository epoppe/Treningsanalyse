import { Suspense } from "react";
import { AnalyseHub } from "@/components/analysis/AnalyseHub";
import { LegacyAnalyseRedirect } from "@/components/navigation/LegacyAnalyseRedirect";
import { AnalysisSkeleton } from "@/components/analysis/ui";
import { mapLegacyAnalyseQuery } from "@/content/legacyRoutes";

export default function AnalysePage({
  searchParams,
}: {
  searchParams: Record<string, string | string[] | undefined>;
}) {
  const destination = mapLegacyAnalyseQuery(searchParams);
  if (destination) {
    return (
      <Suspense fallback={<AnalysisSkeleton className="h-24 w-full" />}>
        <LegacyAnalyseRedirect />
      </Suspense>
    );
  }

  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-6xl space-y-3 px-3 py-4">
          <AnalysisSkeleton className="h-8 w-48" />
          <AnalysisSkeleton className="h-24 w-full" />
        </div>
      }
    >
      <AnalyseHub />
    </Suspense>
  );
}
