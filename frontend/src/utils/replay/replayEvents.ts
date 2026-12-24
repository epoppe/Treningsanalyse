import type { ReplayParticipant } from "@/types/replay";
import { distanceAtTime } from "./replayInterpolation";

export interface ReplayEvent {
  id: string;
  timeSeconds: number;
  label: string;
  kind: "overtake" | "pause" | "finish" | "km";
}

export function detectEvents(reference: ReplayParticipant, competitor: ReplayParticipant | null): ReplayEvent[] {
  const events: ReplayEvent[] = [];
  const duration = reference.durationSeconds;
  for (let km = 1000; km < reference.distanceMeters; km += 1000) {
    const time = reference.samples.find((sample) => sample.distanceMeters >= km)?.elapsedSeconds;
    if (time !== undefined) events.push({ id: `km-${km}`, timeSeconds: time, label: `${km / 1000} km`, kind: "km" });
  }
  for (let index = 1; index < reference.samples.length; index += 1) {
    const previous = reference.samples[index - 1];
    const current = reference.samples[index];
    const dt = current.elapsedSeconds - previous.elapsedSeconds;
    const dd = current.distanceMeters - previous.distanceMeters;
    if (dt >= 8 && dd < 3) {
      events.push({ id: `pause-${index}`, timeSeconds: previous.elapsedSeconds, label: "Pause", kind: "pause" });
    }
  }
  if (duration > 0) events.push({ id: "finish", timeSeconds: duration, label: "Mål", kind: "finish" });
  if (!competitor) return events;

  let leader: "reference" | "competitor" | null = null;
  let pending: "reference" | "competitor" | null = null;
  let pendingSince = 0;
  const step = Math.max(1, duration / 400);
  for (let time = 0; time <= duration; time += step) {
    const refDistance = distanceAtTime(reference.samples, time);
    const otherDistance = distanceAtTime(competitor.samples, Math.min(time, competitor.durationSeconds));
    if (refDistance === null || otherDistance === null) continue;
    const delta = refDistance - otherDistance;
    const next: "reference" | "competitor" | null = Math.abs(delta) < 5 ? leader : delta > 0 ? "reference" : "competitor";
    if (next && next !== leader) {
      if (pending !== next) {
        pending = next;
        pendingSince = time;
      } else if (time - pendingSince >= 3) {
        if (leader) {
          events.push({
            id: `overtake-${time}`,
            timeSeconds: time,
            label: next === "reference" ? "Referansen tar ledelsen" : `${competitor.label} tar ledelsen`,
            kind: "overtake",
          });
        }
        leader = next;
        pending = null;
      }
    } else {
      pending = null;
    }
  }
  return events.sort((a, b) => a.timeSeconds - b.timeSeconds);
}
