"use client";

import { useEffect, useRef, useState } from "react";
import { ReplayEngine } from "@/utils/replay/replayEngine";

export function useReplayEngine(durationSeconds: number) {
  const engineRef = useRef<ReplayEngine | null>(null);
  if (engineRef.current === null) engineRef.current = new ReplayEngine();
  const engine = engineRef.current;
  const [snapshot, setSnapshot] = useState({ state: engine.state, time: 0, speed: engine.speed });
  const lastMetric = useRef(0);

  useEffect(() => {
    engine.load(durationSeconds);
    setSnapshot({ state: engine.state, time: engine.playbackTime, speed: engine.speed });
    const unsubscribe = engine.subscribe(() => {
      const now = performance.now();
      if (engine.state === "PLAYING" && now - lastMetric.current < 120) return;
      lastMetric.current = now;
      setSnapshot({ state: engine.state, time: engine.playbackTime, speed: engine.speed });
    });
    return () => {
      unsubscribe();
    };
  }, [durationSeconds, engine]);

  useEffect(() => {
    let frame = 0;
    const loop = () => {
      engine.tick();
      frame = requestAnimationFrame(loop);
    };
    frame = requestAnimationFrame(loop);
    const onVisibility = () => {
      if (document.hidden) engine.pause();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", onVisibility);
      engine.dispose();
    };
  }, [engine]);

  return { engine, snapshot };
}
