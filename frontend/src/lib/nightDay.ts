export type TimelinePoint = { t: number; v: number };
export type TimelineInterval = {
  start: number;
  end: number;
  stage?: string;
  steps?: number;
  activity_id?: string;
  name?: string | null;
  href?: string | null;
};

export type TimelineTrack = {
  id: string;
  source: string;
  unit: string;
  kind: string;
  status: string;
  valid_count: number;
  aggregated: boolean;
  summary: Record<string, unknown> | null;
  points: TimelinePoint[];
  intervals: TimelineInterval[];
  status_points?: Array<{ t: number; code: number }>;
  gap_ms?: number;
  limitations: string[];
};

export type TimelineResponse = {
  mode: "night" | "day";
  date: string;
  date_meaning: string;
  timezone: string;
  timezone_assumption: boolean;
  window: {
    start_utc: string;
    end_utc: string;
    start_local: string;
    end_local: string;
    duration_seconds: number;
    basis: string;
  };
  sleep: {
    sleep_seconds: number | null;
    sleep_score: number | null;
    awake_seconds: number | null;
    garmin_wake_episodes: number | null;
    derived_awake_period_count: number | null;
    derived_awake_basis: string;
    aggregate_status: string;
  } | null;
  tracks: TimelineTrack[];
  limitations: string[];
  repair: { start_date: string; end_date: string; href: string };
};

export const STATUS_LABEL: Record<string, string> = {
  available: "Data tilgjengelig",
  partial: "Delvis dekning",
  not_synced: "Ikke synkronisert eller ukjent dekning",
  garmin_reported_none: "Garmin har rapportert ingen data",
  rejected_quality: "Data forkastet på grunn av kvalitet",
  reported_empty: "Lagret serie uten gyldige målinger i tidsrommet",
  not_stored: "Kurven lagres ikke lokalt",
  read_error: "Feil ved lokal lesing",
};

export function nightDayHref(mode: "night" | "day", day: string, extra?: Record<string, string>): string {
  const params = new URLSearchParams();
  params.set("visning", mode === "night" ? "natt" : "dogn");
  params.set("date", day);
  Object.entries(extra || {}).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  return `/analyse/restitusjon?${params.toString()}`;
}

export function nearestSample(points: TimelinePoint[], at: number, maxDistanceMs: number): TimelinePoint | null {
  let best: TimelinePoint | null = null;
  let bestDistance = Number.POSITIVE_INFINITY;
  points.forEach((point) => {
    const distance = Math.abs(point.t - at);
    if (distance <= maxDistanceMs && distance < bestDistance) {
      best = point;
      bestDistance = distance;
    }
  });
  return best;
}

export function splitOnGaps(points: TimelinePoint[], gapMs: number): TimelinePoint[][] {
  const segments: TimelinePoint[][] = [];
  let current: TimelinePoint[] = [];
  points.forEach((point) => {
    if (current.length && point.t - current[current.length - 1].t > gapMs) {
      segments.push(current);
      current = [];
    }
    current.push(point);
  });
  if (current.length) segments.push(current);
  return segments;
}

export function formatLocalClock(ms: number, timeZone: string): string {
  return new Intl.DateTimeFormat("nb-NO", {
    timeZone,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(new Date(ms));
}

export function formatMaybe(value: number | null | undefined, unit = ""): string {
  if (value == null) return "Mangler";
  return unit ? `${value} ${unit}` : String(value);
}
