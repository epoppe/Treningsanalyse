"use client";

import { useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { mapLegacyAnalyseQuery } from "@/content/legacyRoutes";
import { LoadingState } from "@/components/ui/PagePrimitives";

export function LegacyAnalyseRedirect() {
  const router = useRouter();
  const searchParams = useSearchParams();

  useEffect(() => {
    const destination = mapLegacyAnalyseQuery(searchParams, window.location.hash || "");
    if (destination) router.replace(destination);
  }, [router, searchParams]);

  return <LoadingState label="Åpner riktig visning…" />;
}
