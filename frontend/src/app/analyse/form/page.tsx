"use client";

import { Suspense } from "react";
import { AnalysisAreaPage } from "@/components/analysis/AnalysisAreaPage";
import { AnalysisSkeleton } from "@/components/analysis/ui";

export default function FormAreaRoute() {
  return (
    <Suspense fallback={<AnalysisSkeleton className="h-72" />}>
      <AnalysisAreaPage areaId="form" />
    </Suspense>
  );
}
