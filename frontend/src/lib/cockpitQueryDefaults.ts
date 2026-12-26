/** Shared React Query defaults for cockpit dashboard hooks. */

export function shouldRetryCockpit(failureCount: number, error: unknown): boolean {
  const message = error instanceof Error ? error.message : "";
  if (/anbefaling|beregning|500|ikke oppdatere/i.test(message)) return false;
  return failureCount < 1;
}

export const COCKPIT_QUERY_DEFAULTS = {
  staleTime: 60_000,
  retry: shouldRetryCockpit,
  refetchOnWindowFocus: false,
} as const;

export const COCKPIT_DELTA_STALE_MS = 30_000;
