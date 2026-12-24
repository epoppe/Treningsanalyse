import type { ReplayMapMode, ReplayMode, ReplayTimeBasis } from "@/types/replay";

const KEY = "treningsanalyse.replay.settings";

export interface ReplaySettings {
  speed: number | null;
  graphs: string[];
  mapMode: ReplayMapMode;
  timeBasis: ReplayTimeBasis;
  mode: ReplayMode;
  targetPace: string;
}

export const DEFAULT_REPLAY_SETTINGS: ReplaySettings = {
  speed: null,
  graphs: ["gap", "timegap", "pace", "heart", "elevation"],
  mapMode: "ORIGINAL_GPS",
  timeBasis: "elapsed",
  mode: "time",
  targetPace: "5:00",
};

export function loadReplaySettings(): ReplaySettings {
  if (typeof window === "undefined") return DEFAULT_REPLAY_SETTINGS;
  try {
    const raw = window.localStorage.getItem(KEY);
    if (!raw) return DEFAULT_REPLAY_SETTINGS;
    return { ...DEFAULT_REPLAY_SETTINGS, ...JSON.parse(raw) };
  } catch {
    return DEFAULT_REPLAY_SETTINGS;
  }
}

export function saveReplaySettings(settings: ReplaySettings) {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(KEY, JSON.stringify(settings));
}
