"use client";

import { Suspense, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { LoadingState } from "@/components/ui/PagePrimitives";

function LegacyRedirectInner({ to }: { to: string }) {
  const router = useRouter();
  const searchParams = useSearchParams();

  useEffect(() => {
    const incoming = new URLSearchParams(searchParams.toString());
    const target = new URL(to, "http://local.test");
    incoming.forEach((value, key) => {
      if (!target.searchParams.has(key)) target.searchParams.set(key, value);
    });
    const query = target.searchParams.toString();
    const hash = window.location.hash || "";
    router.replace(`${target.pathname}${query ? `?${query}` : ""}${hash}`);
  }, [router, searchParams, to]);

  return <LoadingState label="Åpner riktig visning…" />;
}

export function LegacyRedirect({ to }: { to: string }) {
  return (
    <Suspense fallback={<LoadingState label="Åpner riktig visning…" />}>
      <LegacyRedirectInner to={to} />
    </Suspense>
  );
}
