export type ReplayParticipantType =
  | "RECORDED_ACTIVITY"
  | "RECORDED_SEGMENT"
  | "CONSTANT_PACER"
  | "CUSTOM_PACER"
  | "HISTORICAL_REFERENCE";

export type ReplayMode = "time" | "distance" | "single";
export type ReplayMapMode = "ORIGINAL_GPS" | "REFERENCE_ROUTE";
export type ReplayTimeBasis = "elapsed" | "moving";
export type ReplayState = "IDLE" | "LOADING" | "READY" | "PLAYING" | "PAUSED" | "SEEKING" | "FINISHED" | "ERROR";

export interface ReplaySample {
  elapsedSeconds: number;
  movingSeconds: number | null;
  distanceMeters: number;
  latitude: number | null;
  longitude: number | null;
  elevation: number | null;
  speedMps: number | null;
  heartRate: number | null;
  cadence: number | null;
  power: number | null;
  qualityFlags: string[];
}

export interface ReplayParticipant {
  id: string;
  type: ReplayParticipantType;
  label: string;
  color: string;
  activityId: string | null;
  effortId: string | null;
  routeId: string | null;
  segmentId: string | null;
  startTimestamp: string | null;
  durationSeconds: number;
  distanceMeters: number;
  geometryVersion: number | null;
  samples: ReplaySample[];
  quality: string;
  alignment: "gps" | "distance" | "none";
  isReference: boolean;
  finished: boolean;
}

export interface ReplayPoint {
  elapsedSeconds: number;
  distanceMeters: number;
  latitude: number | null;
  longitude: number | null;
  elevation: number | null;
  speedMps: number | null;
  heartRate: number | null;
  cadence: number | null;
  power: number | null;
  gpsKnown: boolean;
  qualityFlags: string[];
}

export const REPLAY_COLORS = {
  reference: "#2563eb",
  record: "#15803d",
  previous: "#ea580c",
  virtual: "#7e22ce",
  other: "#0f766e",
} as const;

export const PLAYBACK_SPEEDS = [0.25, 0.5, 1, 2, 5, 10, 20, 30, 50, 100, 200] as const;
export const HALF_MARATHON_METERS = 21097.5;
export const GPS_GAP_SECONDS = 5;
export const MAX_REPLAY_PARTICIPANTS = 5;
