import { PLAYBACK_SPEEDS, type ReplayState } from "@/types/replay";

export interface ReplayClock {
  now(): number;
}

export const systemClock: ReplayClock = {
  now: () => (typeof performance !== "undefined" ? performance.now() : Date.now()),
};

export function defaultPlaybackSpeed(durationSeconds: number): number {
  if (durationSeconds < 180) return 1;
  if (durationSeconds < 600) return 5;
  if (durationSeconds < 1800) return 10;
  if (durationSeconds < 5400) return 30;
  return 50;
}

export function expectedPlaybackSeconds(durationSeconds: number, speed: number): number {
  if (!(speed > 0)) return durationSeconds;
  return durationSeconds / speed;
}

export class ReplayEngine {
  state: ReplayState = "IDLE";
  playbackTime = 0;
  speed = 1;
  duration = 0;
  loop: { start: number; end: number } | null = null;
  private anchorClock = 0;
  private anchorPlayback = 0;
  private clock: ReplayClock;
  private frame: number | null = null;
  private listeners = new Set<() => void>();

  constructor(clock: ReplayClock = systemClock) {
    this.clock = clock;
  }

  subscribe(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  load(durationSeconds: number, speed?: number) {
    this.duration = Math.max(0, durationSeconds);
    this.playbackTime = 0;
    this.speed = speed ?? defaultPlaybackSpeed(this.duration);
    this.state = "READY";
    this.emit();
  }

  play() {
    if (this.state === "FINISHED") this.playbackTime = 0;
    if (this.duration <= 0) {
      this.state = "ERROR";
      this.emit();
      return;
    }
    this.anchorClock = this.clock.now();
    this.anchorPlayback = this.playbackTime;
    this.state = "PLAYING";
    this.emit();
  }

  pause() {
    if (this.state !== "PLAYING") return;
    this.sync();
    this.state = "PAUSED";
    this.emit();
  }

  stop() {
    this.playbackTime = 0;
    this.state = this.duration > 0 ? "READY" : "IDLE";
    this.emit();
  }

  seek(timeSeconds: number) {
    this.state = "SEEKING";
    this.playbackTime = this.clamp(timeSeconds);
    if (this.playbackTime >= this.duration && this.duration > 0) this.state = "FINISHED";
    else this.state = "PAUSED";
    this.anchorClock = this.clock.now();
    this.anchorPlayback = this.playbackTime;
    this.emit();
  }

  setSpeed(speed: number) {
    this.sync();
    const allowed = PLAYBACK_SPEEDS.includes(speed as (typeof PLAYBACK_SPEEDS)[number]) ? speed : this.speed;
    this.speed = allowed;
    this.anchorClock = this.clock.now();
    this.anchorPlayback = this.playbackTime;
    this.emit();
  }

  setLoop(start: number, end: number) {
    this.loop = end > start ? { start, end } : null;
  }

  tick() {
    if (this.state !== "PLAYING") return this.playbackTime;
    this.sync();
    if (this.loop && this.playbackTime >= this.loop.end) {
      this.playbackTime = this.loop.start;
      this.anchorClock = this.clock.now();
      this.anchorPlayback = this.playbackTime;
    } else if (this.playbackTime >= this.duration) {
      this.playbackTime = this.duration;
      this.state = "FINISHED";
    }
    this.emit();
    return this.playbackTime;
  }

  dispose() {
    this.state = "IDLE";
    this.listeners.clear();
    if (this.frame !== null && typeof cancelAnimationFrame === "function") cancelAnimationFrame(this.frame);
    this.frame = null;
  }

  private sync() {
    if (this.state !== "PLAYING") return;
    const elapsedWall = Math.max(0, (this.clock.now() - this.anchorClock) / 1000);
    this.playbackTime = this.clamp(this.anchorPlayback + elapsedWall * this.speed);
  }

  private clamp(value: number) {
    if (!Number.isFinite(value)) return 0;
    return Math.min(this.duration, Math.max(0, value));
  }

  private emit() {
    this.listeners.forEach((listener) => listener());
  }
}
