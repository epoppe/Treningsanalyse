"use client";

import { Suspense } from "react";
import { RecordsArchive } from "@/components/records/RecordsArchive";
import { LoadingState } from "@/components/ui/PagePrimitives";

export default function RecordsPage() {
  return (
    <Suspense fallback={<LoadingState label="Laster rekorder…" />}>
      <RecordsArchive />
    </Suspense>
  );
}
