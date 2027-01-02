"use client";

import Link from "next/link";
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReplayEngine } from "@/utils/replay/replayEngine";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartHoverGuide, useChartHover } from "@/components/charts/ChartHoverLabel";
import { InfoTooltip } from "@/components/ui/InfoTooltip";
import { useReplayEngine } from "@/hooks/useReplayEngine";
import {
  HALF_MARATHON_METERS,
  MAX_REPLAY_PARTICIPANTS,
  PLAYBACK_SPEEDS,
  REPLAY_COLORS,
  type ReplayMode,
  type ReplayParticipant,
  type ReplaySample,
} from "@/types/replay";
import type { FitRecord } from "@/utils/activityComparison";
import { detectEvents } from "@/utils/replay/replayEvents";
import { distanceLead, formatDistanceLead, formatReferenceTimeLead, formatTimeLead, paceLastMeters, requiredPace, timeLead } from "@/utils/replay/replayGap";
import { distanceAtTime, pointAtDistance, pointAtTime, timeAtDistance } from "@/utils/replay/replayInterpolation";
import { expectedPlaybackSeconds } from "@/utils/replay/replayEngine";
import { placeOnRoute, recordedParticipant, routeFromPoints, samplesForBasis, sliceSamples, virtualParticipant } from "@/utils/replay/replayParticipants";
import { customSplitSamples, historicalPacingSamples, splitStrategySamples, type PacingStrategy, type SplitInterval } from "@/utils/replay/pacingStrategies";
import { loadReplaySettings, saveReplaySettings, type ReplaySettings } from "@/utils/replay/replaySettings";
import { PRESET_TARGETS, parseClock, targetFromPace, targetFromSpeedKmh, targetFromTime } from "@/utils/replay/virtualPacer";

interface ActivityOption {
  activityId: string;
  activityName: string;
  distance: number;
  duration: number;
}

function formatClock(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "—";
  const whole = Math.max(0, Math.round(seconds));
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  const rest = whole % 60;
  if (hours > 0) return `${hours}:${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function formatPace(speedMps: number | null): string {
  if (speedMps === null || speedMps <= 0) return "—";
  return `${formatClock(1000 / speedMps)} /km`;
}

function evenIntervals(distanceMeters: number, timeSeconds: number, stepMeters: number): SplitInterval[] {
  const intervals: SplitInterval[] = [];
  let covered = 0;
  while (covered < distanceMeters - 1e-6) {
    const chunk = Math.min(stepMeters, distanceMeters - covered);
    intervals.push({ distanceMeters: chunk, timeSeconds: (timeSeconds * chunk) / distanceMeters });
    covered += chunk;
  }
  return intervals;
}

export function ActivityReplay({
  activityId,
  competitorIds,
  segment,
}: {
  activityId: string;
  competitorIds: string[];
  segment?: { startDistanceM: number; endDistanceM: number; name: string } | null;
}) {
  const [records, setRecords] = useState<Record<string, FitRecord[]>>({});
  const [routePoints, setRoutePoints] = useState<number[][]>([]);
  const [error, setError] = useState<string | null>(null);
  const [settings, setSettings] = useState<ReplaySettings>({ speed: null, graphs: ["gap", "timegap", "pace", "heart", "elevation"], mapMode: "ORIGINAL_GPS", timeBasis: "elapsed", mode: "time", targetPace: "5:00" });
  const [targetExact, setTargetExact] = useState<number | null>(null);
  const [extraIds, setExtraIds] = useState(competitorIds);
  const [options, setOptions] = useState<ActivityOption[]>([]);
  const [pacerOn, setPacerOn] = useState(false);
  const [pacerDistance, setPacerDistance] = useState("");
  const [customTime, setCustomTime] = useState("25:00");
  const [paceText, setPaceText] = useState("5:00");
  const [speedText, setSpeedText] = useState("12");
  const [strategy, setStrategy] = useState<PacingStrategy>("EVEN_SPLIT");
  const [splitAdvantage, setSplitAdvantage] = useState("120");
  const [splitText, setSplitText] = useState("");
  const [splitError, setSplitError] = useState<string | null>(null);
  const [follow, setFollow] = useState<"route" | "reference" | "leader" | "selected">("route");
  const [selectedId, setSelectedId] = useState(activityId);
  const [loopStart, setLoopStart] = useState<number | null>(null);
  const [loopEnd, setLoopEnd] = useState<number | null>(null);
  const shellRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setSettings(loadReplaySettings());
    setExtraIds(competitorIds);
  }, [competitorIds]);

  const ids = useMemo(
    () => [activityId, ...extraIds.filter((id) => id !== activityId)].slice(0, MAX_REPLAY_PARTICIPANTS),
    [activityId, extraIds],
  );

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const loaded: Record<string, FitRecord[]> = {};
        for (const id of ids) {
          const response = await fetch(`/api/activities/${id}/details`);
          if (!response.ok) throw new Error("Kunne ikke hente tidsserien");
          loaded[id] = await response.json();
        }
        const geometry = await fetch(`/api/activities/${activityId}/route-geometry`);
        const route = geometry.ok ? await geometry.json() : null;
        if (!cancelled) {
          setRecords(loaded);
          setRoutePoints(Array.isArray(route?.points) ? route.points : []);
        }
      } catch (cause) {
        if (!cancelled) setError(cause instanceof Error ? cause.message : "Avspillingen feilet");
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [ids, activityId]);

  useEffect(() => {
    let cancelled = false;
    fetch(`/api/activities?running=true&limit=12&exclude_activity_id=${activityId}`)
      .then((response) => (response.ok ? response.json() : []))
      .then((rows: ActivityOption[]) => {
        if (!cancelled && Array.isArray(rows)) setOptions(rows);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [activityId]);

  const participants = useMemo(() => {
    const built: ReplayParticipant[] = [];
    ids.forEach((id, index) => {
      const rows = records[id];
      if (!rows) return;
      const participant = recordedParticipant(id, index === 0 ? "Referanse" : `Økt ${id}`, rows, {
        reference: index === 0,
        color: index === 0 ? REPLAY_COLORS.reference : index === 1 ? REPLAY_COLORS.previous : REPLAY_COLORS.other,
        type: segment ? "RECORDED_SEGMENT" : index === 0 ? "HISTORICAL_REFERENCE" : "RECORDED_ACTIVITY",
      });
      if (segment) participant.samples = sliceSamples(participant.samples, segment.startDistanceM, segment.endDistanceM);
      participant.samples = samplesForBasis(participant.samples, settings.timeBasis);
      const last = participant.samples[participant.samples.length - 1];
      participant.durationSeconds = last?.elapsedSeconds ?? 0;
      participant.distanceMeters = last?.distanceMeters ?? 0;
      built.push(participant);
    });
    if (pacerOn && built.length < MAX_REPLAY_PARTICIPANTS && built[0]) {
      const distance = Number(pacerDistance) || built[0].distanceMeters;
      const seconds = targetExact ?? parseClock(customTime);
      const target = seconds ? targetFromTime(distance, seconds) : null;
      if (target) {
        let samples: ReplaySample[] | undefined;
        if (strategy === "NEGATIVE_SPLIT" || strategy === "POSITIVE_SPLIT" || strategy === "EVEN_SPLIT") {
          samples = splitStrategySamples(target.distanceMeters, target.targetTimeSeconds, strategy, Number(splitAdvantage) || 0) ?? undefined;
        } else if (strategy === "HISTORICAL_PACING") {
          samples = historicalPacingSamples(built[0].samples, target.targetTimeSeconds) ?? undefined;
        } else if (strategy === "CUSTOM_SPLITS") {
          const intervals = splitText.split(/[\n,;]+/).map((part) => part.trim()).filter(Boolean).map((part) => {
            const [distancePart, timePart] = part.split("=");
            return { distanceMeters: Number(distancePart), timeSeconds: Number(timePart) };
          });
          const custom = customSplitSamples(intervals, target.distanceMeters, target.targetTimeSeconds);
          samples = custom.samples ?? undefined;
        }
        if (samples) {
          const pacer = virtualParticipant("virtual-pacer", strategy === "EVEN_SPLIT" ? "Virtuell konkurrent" : "Disponering", target, strategy === "EVEN_SPLIT" ? undefined : samples);
          pacer.samples = samplesForBasis(pacer.samples, settings.timeBasis);
          if (routePoints.length > 1) pacer.samples = placeOnRoute(pacer.samples, routeFromPoints(routePoints));
          const last = pacer.samples[pacer.samples.length - 1];
          pacer.durationSeconds = last?.elapsedSeconds ?? target.targetTimeSeconds;
          built.push(pacer);
        }
      }
    }
    if (settings.mapMode === "REFERENCE_ROUTE" && routePoints.length > 1) {
      const route = routeFromPoints(routePoints);
      built.forEach((participant) => {
        participant.samples = placeOnRoute(participant.samples, route);
      });
    }
    return built.slice(0, settings.mode === "single" ? 1 : MAX_REPLAY_PARTICIPANTS);
  }, [ids, records, segment, pacerOn, pacerDistance, customTime, targetExact, strategy, splitAdvantage, splitText, routePoints, settings.mapMode, settings.mode, settings.timeBasis]);

  const reference = participants.find((item) => item.isReference) ?? participants[0];
  const duration = Math.max(0, ...participants.map((item) => item.durationSeconds));
  const { engine, snapshot } = useReplayEngine(duration || 0);

  useEffect(() => {
    if (!pacerDistance && reference) {
      setPacerDistance(String(Math.round(reference.distanceMeters)));
      const seconds = Math.round(reference.durationSeconds);
      setCustomTime(formatClock(seconds));
      const target = targetFromTime(reference.distanceMeters, reference.durationSeconds);
      if (target) {
        setPaceText(formatClock(target.paceSecondsPerKm));
        setSpeedText((target.speedMps * 3.6).toFixed(2));
      }
    }
  }, [pacerDistance, reference]);

  useEffect(() => {
    if (settings.speed) engine.setSpeed(settings.speed);
  }, [engine, settings.speed, duration]);

  useEffect(() => {
    saveReplaySettings(settings);
  }, [settings]);

  useEffect(() => {
    shellRef.current?.focus();
  }, [reference?.id]);

  useEffect(() => {
    const node = shellRef.current;
    if (!node) return;
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT")) return;
      if (event.code === "Space") {
        event.preventDefault();
        if (engine.state === "PLAYING") engine.pause();
        else engine.play();
      } else if (event.key === "ArrowRight") engine.seek(engine.playbackTime + (event.shiftKey ? 60 : 10));
      else if (event.key === "ArrowLeft") engine.seek(engine.playbackTime - (event.shiftKey ? 60 : 10));
      else if (event.key === "ArrowUp") {
        event.preventDefault();
        const index = PLAYBACK_SPEEDS.indexOf(engine.speed as (typeof PLAYBACK_SPEEDS)[number]);
        engine.setSpeed(PLAYBACK_SPEEDS[Math.min(PLAYBACK_SPEEDS.length - 1, index + 1)] ?? engine.speed);
      } else if (event.key === "ArrowDown") {
        event.preventDefault();
        const index = PLAYBACK_SPEEDS.indexOf(engine.speed as (typeof PLAYBACK_SPEEDS)[number]);
        engine.setSpeed(PLAYBACK_SPEEDS[Math.max(0, index - 1)] ?? engine.speed);
      } else if (event.key === "Home") engine.seek(0);
      else if (event.key === "End") engine.seek(engine.duration);
      else if (event.key === "f" || event.key === "F") void node.requestFullscreen?.();
      else if (event.key === "Escape" && document.fullscreenElement) void document.exitFullscreen();
    };
    node.addEventListener("keydown", onKey);
    return () => node.removeEventListener("keydown", onKey);
  }, [engine]);

  const mode: ReplayMode = settings.mode;
  const sharedDistance = reference ? distanceAtTime(reference.samples, snapshot.time) : null;

  const rows = participants.map((participant) => {
    const point = mode === "distance" && sharedDistance !== null
      ? pointAtDistance(participant.samples, sharedDistance)
      : pointAtTime(participant.samples, Math.min(snapshot.time, participant.durationSeconds));
    const refPoint = reference
      ? (mode === "distance" && sharedDistance !== null ? pointAtDistance(reference.samples, sharedDistance) : pointAtTime(reference.samples, Math.min(snapshot.time, reference.durationSeconds)))
      : null;
    const compareDistance = mode === "distance" ? sharedDistance : refPoint?.distanceMeters ?? null;
    const passage = compareDistance === null ? null : timeAtDistance(participant.samples, compareDistance);
    const refPassage = compareDistance === null || !reference ? null : timeAtDistance(reference.samples, compareDistance);
    const recent = point && point.distanceMeters >= 500
      ? paceLastMeters(timeAtDistance(participant.samples, point.distanceMeters), timeAtDistance(participant.samples, point.distanceMeters - 500), 500)
      : null;
    return {
      participant,
      point,
      passage,
      distanceLead: participant.isReference ? 0 : distanceLead(refPoint?.distanceMeters ?? null, point?.distanceMeters ?? null),
      timeLead: participant.isReference ? 0 : timeLead(refPassage, passage),
      recentPace: recent,
      finished: snapshot.time >= participant.durationSeconds - 1e-6,
    };
  });
  const leaderDistance = Math.max(0, ...rows.map((row) => row.point?.distanceMeters ?? 0));
  const standings = [...rows].sort((a, b) => {
    if (mode === "distance") return (a.passage ?? Number.POSITIVE_INFINITY) - (b.passage ?? Number.POSITIVE_INFINITY) || a.participant.id.localeCompare(b.participant.id);
    if (a.finished && b.finished) return a.participant.durationSeconds - b.participant.durationSeconds || a.participant.id.localeCompare(b.participant.id);
    return (b.point?.distanceMeters ?? -1) - (a.point?.distanceMeters ?? -1) || a.participant.id.localeCompare(b.participant.id);
  });

  const events = useMemo(
    () => (reference ? detectEvents(reference, participants.find((item) => !item.isReference) ?? null) : []),
    [reference, participants],
  );
  const comparableDistance = reference
    ? participants.every((item) => Math.abs(item.distanceMeters - reference.distanceMeters) <= Math.max(50, reference.distanceMeters * 0.03))
    : true;
  const seekTo = useCallback((time: number) => engine.seek(time), [engine]);
  const selected = participants.find((item) => item.id === selectedId) ?? reference;
  const selectedNow = selected
    ? (mode === "distance" && sharedDistance !== null ? pointAtDistance(selected.samples, sharedDistance) : pointAtTime(selected.samples, Math.min(snapshot.time, selected.durationSeconds)))
    : null;
  const refNow = reference
    ? (mode === "distance" && sharedDistance !== null ? pointAtDistance(reference.samples, sharedDistance) : pointAtTime(reference.samples, Math.min(snapshot.time, reference.durationSeconds)))
    : null;
  const targetDistance = Number(pacerDistance) || reference?.distanceMeters || 0;
  const targetSeconds = targetExact ?? parseClock(customTime);
  const remainingDistance = reference && refNow && targetDistance > 0 ? targetDistance - refNow.distanceMeters : null;
  const remainingTime = targetSeconds !== null ? targetSeconds - snapshot.time : null;
  const activityShorter = Boolean(reference && targetDistance > reference.distanceMeters + 5);
  const needPace = !activityShorter && remainingDistance !== null && remainingTime !== null
    ? requiredPace(remainingTime, remainingDistance)
    : null;

  const chartData = useMemo(() => {
    if (!reference) return [];
    const chartRows = [];
    const steps = 120;
    for (let index = 0; index <= steps; index += 1) {
      const time = (duration * index) / steps;
      const refPoint = pointAtTime(reference.samples, Math.min(time, reference.durationSeconds));
      const other = participants.find((item) => !item.isReference);
      const refDistance = refPoint?.distanceMeters ?? null;
      const otherDistance = other ? distanceAtTime(other.samples, Math.min(time, other.durationSeconds)) : null;
      chartRows.push({
        time,
        gap: other ? distanceLead(refDistance, otherDistance) : 0,
        timegap: other && refDistance !== null ? timeLead(timeAtDistance(reference.samples, refDistance), timeAtDistance(other.samples, refDistance)) : null,
        pace: time <= reference.durationSeconds ? refPoint?.speedMps ?? null : null,
        heart: time <= reference.durationSeconds ? refPoint?.heartRate ?? null : null,
        elevation: time <= reference.durationSeconds ? refPoint?.elevation ?? null : null,
        cadence: time <= reference.durationSeconds ? refPoint?.cadence ?? null : null,
      });
    }
    return chartRows;
  }, [reference, participants, duration]);

  const applyTarget = (distance: number, seconds: number) => {
    const target = targetFromTime(distance, seconds);
    if (!target) return;
    setPacerDistance(String(distance));
    setTargetExact(seconds);
    setCustomTime(formatClock(seconds));
    setPaceText(formatClock(target.paceSecondsPerKm));
    setSpeedText((target.speedMps * 3.6).toFixed(2));
    setSplitError(null);
  };

  if (error) return <p role="alert" className="p-4 text-sm text-rose-800">{error}</p>;
  if (!reference) return <p role="status" className="p-4 text-sm text-slate-600">Laster avspilling…</p>;

  const playbackSeconds = expectedPlaybackSeconds(duration, snapshot.speed);
  const leader = standings[0]?.participant;
  const followTarget = follow === "reference" ? reference : follow === "leader" ? leader : follow === "selected" ? selected : null;

  return (
    <div ref={shellRef} tabIndex={0} className="min-w-0 space-y-3 outline-none" aria-label="Avspilling av løpetur">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-xl font-semibold text-slate-900">Spill av løpetur</h1>
        <InfoTooltip metric="replay_shared_time" />
        <span className="rounded bg-slate-900 px-2 py-0.5 text-xs text-white">{mode === "time" ? "Felles tid" : mode === "distance" ? "Felles distanse" : "Enkel aktivitet"}</span>
        {segment ? <span className="text-sm text-slate-600">{segment.name}</span> : null}
        <button type="button" className="rounded border px-2 py-1 text-sm" onClick={() => void shellRef.current?.requestFullscreen?.()}>Fullskjerm</button>
        <span className="text-xs text-slate-600">Standardiserte forhold er avslått til ekvivalent tempo er validert. Faktiske tider beholdes.</span>
      </div>

      <div className="flex flex-wrap gap-2 text-sm">
        {(["time", "distance", "single"] as ReplayMode[]).map((item) => (
          <button key={item} type="button" className={`rounded px-2 py-1 ${mode === item ? "bg-slate-900 text-white" : "bg-slate-100"}`} onClick={() => setSettings((current) => ({ ...current, mode: item }))}>
            {item === "time" ? "Felles tid" : item === "distance" ? "Felles distanse" : "Enkel aktivitet"}
          </button>
        ))}
        <InfoTooltip metric={mode === "distance" ? "replay_shared_distance" : "replay_shared_time"} />
        <button type="button" className="rounded border px-2 py-1" onClick={() => setSettings((current) => ({ ...current, mapMode: current.mapMode === "ORIGINAL_GPS" ? "REFERENCE_ROUTE" : "ORIGINAL_GPS" }))}>
          {settings.mapMode === "REFERENCE_ROUTE" ? "Referanserute" : "Original GPS"}
        </button>
        <InfoTooltip metric="replay_reference_route" />
        <button type="button" className="rounded border px-2 py-1" onClick={() => setSettings((current) => ({ ...current, timeBasis: current.timeBasis === "elapsed" ? "moving" : "elapsed" }))}>
          {settings.timeBasis === "elapsed" ? "Total tid" : "Tid i bevegelse"}
        </button>
      </div>

      <div className="grid min-w-0 gap-3 lg:grid-cols-[minmax(0,1.4fr)_minmax(16rem,0.8fr)]">
        <div className="min-w-0">
          <ReplayMap
            participants={participants}
            engine={engine}
            follow={follow}
            followId={followTarget?.id ?? null}
          />
        </div>
        <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-3 text-sm">
          <h2 className="font-medium">Resultatliste</h2>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full whitespace-nowrap text-left text-xs">
              <thead>
                <tr className="text-slate-500">
                  <th>Plass</th><th>Deltaker</th><th>Distanse</th><th>Tid</th><th>Til leder</th><th>Tidsforskjell</th><th>500 m</th><th>Puls</th>
                </tr>
              </thead>
              <tbody>
                {standings.map((row, index) => {
                  const behind = leaderDistance - (row.point?.distanceMeters ?? 0);
                  return (
                    <tr key={row.participant.id}>
                      <td>
                        <button type="button" className="underline" onClick={() => setSelectedId(row.participant.id)}>{index + 1}</button>
                      </td>
                      <td style={{ color: row.participant.color }}>
                        {row.participant.label}
                        {row.participant.isReference ? " · referanse" : ""}
                        {index === 0 ? " · leder" : ""}
                        {row.finished ? " · fullført" : ""}
                      </td>
                      <td>{row.point ? `${Math.round(row.point.distanceMeters)} m` : "—"}</td>
                      <td>{formatClock(mode === "distance" ? row.passage : row.finished ? row.participant.durationSeconds : snapshot.time)}</td>
                      <td>{index === 0 ? "Leder" : `${Math.round(behind)} m bak`}</td>
                      <td>{row.participant.isReference ? "—" : formatReferenceTimeLead(row.timeLead)}</td>
                      <td>{formatPace(row.recentPace)}</td>
                      <td>{row.point?.heartRate == null ? "—" : Math.round(row.point.heartRate)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-slate-600">
            Distanseforskjell <InfoTooltip metric="replay_distance_gap" /> {formatDistanceLead(standings.find((row) => !row.participant.isReference)?.distanceLead ?? null)}
          </p>
          <p className="text-xs text-slate-600">
            Tidsforskjell ved felles distanse <InfoTooltip metric="replay_time_gap" /> {formatReferenceTimeLead(standings.find((row) => !row.participant.isReference)?.timeLead ?? null)}
          </p>
          <p className="text-xs text-slate-600">Måltallene gjelder {mode === "distance" ? "samme punkt i løypa" : "samme avspillingstid"}.</p>
          {comparableDistance ? null : <p className="text-xs text-amber-800">Deltakerne har ulik totaldistanse. Sammenligningen gjelder bare felles passert distanse.</p>}
        </section>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white" onClick={() => (engine.state === "PLAYING" ? engine.pause() : engine.play())}>
          {snapshot.state === "PLAYING" ? "Pause" : "Start"}
        </button>
        <button type="button" className="rounded border px-3 py-1.5 text-sm" onClick={() => engine.stop()}>Stopp</button>
        <button type="button" className="rounded border px-3 py-1.5 text-sm" onClick={() => engine.seek(0)}>Start på nytt</button>
        <button type="button" className="rounded border px-3 py-1.5 text-sm" onClick={() => engine.seek(engine.playbackTime - 10)}>-10 s</button>
        <button type="button" className="rounded border px-3 py-1.5 text-sm" onClick={() => engine.seek(engine.playbackTime + 10)}>+10 s</button>
        <label className="text-sm">Hastighet
          <select className="ml-2 rounded border px-2 py-1" value={snapshot.speed} onChange={(event) => { const speed = Number(event.target.value); engine.setSpeed(speed); setSettings((current) => ({ ...current, speed })); }}>
            {PLAYBACK_SPEEDS.map((speed) => <option key={speed} value={speed}>{String(speed).replace(".", ",")}x</option>)}
          </select>
        </label>
        <span className="text-xs text-slate-600">Avspillingstid {formatClock(playbackSeconds)}</span>
        <button type="button" className="rounded border px-2 py-1 text-sm" onClick={() => setFollow("route")}>Vis hele ruten</button>
        <button type="button" className="rounded border px-2 py-1 text-sm" onClick={() => setFollow("reference")}>Følg referanseløper</button>
        <button type="button" className="rounded border px-2 py-1 text-sm" onClick={() => setFollow("leader")}>Følg leder</button>
        <button type="button" className="rounded border px-2 py-1 text-sm" onClick={() => setFollow("selected")}>Følg valgt deltaker</button>
      </div>

      <label className="block text-sm">
        Tidslinje {formatClock(snapshot.time)} / {formatClock(duration)} · {Math.round(refNow?.distanceMeters ?? 0)} m · {String(snapshot.speed).replace(".", ",")}x
        <input
          className="mt-1 w-full"
          type="range"
          min={0}
          max={duration || 0}
          step={0.1}
          value={snapshot.time}
          aria-label="Avspillingstid"
          onChange={(event) => engine.seek(Number(event.target.value))}
        />
      </label>
      <div className="flex flex-wrap gap-1">
        {events.map((event) => (
          <button key={event.id} type="button" className="rounded bg-slate-100 px-2 py-0.5 text-xs" onClick={() => engine.seek(event.timeSeconds)}>{event.label}</button>
        ))}
        <button type="button" className="rounded border px-2 py-0.5 text-xs" onClick={() => setLoopStart(snapshot.time)}>Sett intervallstart</button>
        <button type="button" className="rounded border px-2 py-0.5 text-xs" onClick={() => setLoopEnd(snapshot.time)}>Sett intervallslutt</button>
        <button
          type="button"
          className="rounded border px-2 py-0.5 text-xs"
          onClick={() => {
            if (loopStart !== null && loopEnd !== null && loopEnd > loopStart) engine.setLoop(loopStart, loopEnd);
          }}
        >
          Gjenta intervall
        </button>
      </div>

      <section className="grid gap-2 rounded-lg border border-slate-200 bg-white p-3 text-sm md:grid-cols-4">
        <p>Forløpt tid: {formatClock(mode === "distance" ? selected && sharedDistance !== null ? timeAtDistance(selected.samples, sharedDistance) : null : snapshot.time)}</p>
        <p>Distanse: {selectedNow ? `${Math.round(selectedNow.distanceMeters)} m` : "—"}</p>
        <p>Gjennomsnittstempo: {selectedNow && selectedNow.elapsedSeconds > 0 ? formatPace(selectedNow.distanceMeters / selectedNow.elapsedSeconds) : "—"}</p>
        <p>Tempo siste 100 m: {selected && selectedNow && selectedNow.distanceMeters >= 100 ? formatPace(paceLastMeters(timeAtDistance(selected.samples, selectedNow.distanceMeters), timeAtDistance(selected.samples, selectedNow.distanceMeters - 100), 100)) : "—"}</p>
        <p>Puls: {selectedNow?.heartRate == null ? "—" : Math.round(selectedNow.heartRate)}</p>
        <p>Kadens: {selectedNow?.cadence == null ? "—" : Math.round(selectedNow.cadence)}</p>
        <p>Effekt: {selectedNow?.power == null ? "—" : Math.round(selectedNow.power)}</p>
        <p>Høyde: {selectedNow?.elevation == null ? "—" : `${Math.round(selectedNow.elevation)} m`}</p>
        <p>GPS: {selectedNow?.gpsKnown ? "Kjent posisjon" : "Usikker posisjon"}</p>
        <p>Distanseforskjell: {formatDistanceLead(rows.find((row) => row.participant.id === selected?.id)?.distanceLead ?? null)}</p>
        <p>Tidsforskjell: {selected?.isReference ? "Referanse" : formatReferenceTimeLead(rows.find((row) => row.participant.id === selected?.id)?.timeLead ?? null)}</p>
      </section>

      <div className="flex flex-wrap gap-2 text-xs">
        {[
          ["gap", "Distanseforskjell"],
          ["timegap", "Tidsforskjell"],
          ["pace", "Fart"],
          ["heart", "Puls"],
          ["elevation", "Høyde"],
          ["cadence", "Kadens"],
        ].map(([key, label]) => (
          <label key={key} className="flex items-center gap-1">
            <input
              type="checkbox"
              checked={settings.graphs.includes(key)}
              onChange={() => setSettings((current) => ({
                ...current,
                graphs: current.graphs.includes(key) ? current.graphs.filter((item) => item !== key) : [...current.graphs, key],
              }))}
            />
            {label}
          </label>
        ))}
      </div>

      {settings.graphs.includes("gap") ? <ReplayChart title="Distanseforskjell" data={chartData} dataKey="gap" duration={duration} engine={engine} onSeek={seekTo} /> : null}
      {settings.graphs.includes("timegap") ? <ReplayChart title="Tidsforskjell" data={chartData} dataKey="timegap" duration={duration} engine={engine} onSeek={seekTo} /> : null}
      {settings.graphs.includes("pace") ? <ReplayChart title="Fart" data={chartData} dataKey="pace" duration={duration} engine={engine} onSeek={seekTo} /> : null}
      {settings.graphs.includes("heart") ? <ReplayChart title="Puls" data={chartData} dataKey="heart" duration={duration} engine={engine} onSeek={seekTo} /> : null}
      {settings.graphs.includes("elevation") ? <ReplayChart title="Høyde" data={chartData} dataKey="elevation" duration={duration} engine={engine} onSeek={seekTo} /> : null}
      {settings.graphs.includes("cadence") ? <ReplayChart title="Kadens" data={chartData} dataKey="cadence" duration={duration} engine={engine} onSeek={seekTo} /> : null}

      <section className="rounded-lg border border-slate-200 bg-white p-3 text-sm">
        <h2 className="font-medium">Deltakere</h2>
        <p className="mt-1 text-xs text-slate-600">Opptil fem deltakere. Valgte aktiviteter fra sammenligningen gjenbrukes.</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {options.map((option) => {
            const active = extraIds.includes(String(option.activityId));
            return (
              <button
                key={option.activityId}
                type="button"
                className={`rounded border px-2 py-1 text-xs ${active ? "bg-slate-900 text-white" : ""}`}
                onClick={() => setExtraIds((current) => {
                  const id = String(option.activityId);
                  if (current.includes(id)) return current.filter((item) => item !== id);
                  if (current.length + 1 >= MAX_REPLAY_PARTICIPANTS) return current;
                  return [...current, id];
                })}
              >
                {option.activityName} · {Math.round(option.distance)} m
              </button>
            );
          })}
        </div>
      </section>

      <section className="rounded-lg border border-slate-200 bg-white p-3 text-sm">
        <h2 className="flex items-center gap-1 font-medium">Virtuell konkurrent <InfoTooltip metric="replay_virtual" /></h2>
        <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" className="rounded border px-2 py-1" onClick={() => setPacerOn((value) => !value)}>{pacerOn ? "Fjern virtuell konkurrent" : "Legg til virtuell konkurrent"}</button>
          <select
            className="rounded border px-2 py-1"
            aria-label="Forhåndsdefinert mål"
            defaultValue=""
            onChange={(event) => {
              const preset = PRESET_TARGETS.find((item) => item.id === event.target.value);
              if (preset) applyTarget(preset.distanceMeters, preset.timeSeconds);
              setPacerOn(true);
            }}
          >
            <option value="">Velg mål</option>
            {PRESET_TARGETS.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select>
          <label>Distanse m<input className="ml-1 w-24 rounded border px-2 py-1" value={pacerDistance} onChange={(event) => setPacerDistance(event.target.value)} /></label>
          <label>Sluttid<input className="ml-1 w-24 rounded border px-2 py-1" value={customTime} onChange={(event) => {
            setCustomTime(event.target.value);
            const seconds = parseClock(event.target.value);
            const distance = Number(pacerDistance);
            if (seconds && distance > 0) applyTarget(distance, seconds);
          }} aria-label="Egendefinert sluttid" /></label>
          <label>Tempo<input className="ml-1 w-20 rounded border px-2 py-1" value={paceText} onChange={(event) => {
            setPaceText(event.target.value);
            const pace = parseClock(event.target.value);
            const distance = Number(pacerDistance);
            const target = pace && distance > 0 ? targetFromPace(distance, pace) : null;
            if (target) applyTarget(target.distanceMeters, target.targetTimeSeconds);
          }} aria-label="Tempo minutter per kilometer" /></label>
          <label>km/t<input className="ml-1 w-16 rounded border px-2 py-1" value={speedText} onChange={(event) => {
            setSpeedText(event.target.value);
            const distance = Number(pacerDistance);
            const target = distance > 0 ? targetFromSpeedKmh(distance, Number(event.target.value.replace(",", "."))) : null;
            if (target) applyTarget(target.distanceMeters, target.targetTimeSeconds);
          }} aria-label="Hastighet kilometer i timen" /></label>
          <select className="rounded border px-2 py-1" value={strategy} onChange={(event) => setStrategy(event.target.value as PacingStrategy)}>
            <option value="EVEN_SPLIT">Jevn fart</option>
            <option value="NEGATIVE_SPLIT">Negativ splitt</option>
            <option value="POSITIVE_SPLIT">Positiv splitt</option>
            <option value="CUSTOM_SPLITS">Egendefinerte intervaller</option>
            <option value="HISTORICAL_PACING">Historisk disponering</option>
          </select>
          <InfoTooltip metric="replay_negative_split" />
          <input className="w-24 rounded border px-2 py-1" value={splitAdvantage} onChange={(event) => setSplitAdvantage(event.target.value)} aria-label="Sekunder raskere andre halvdel" />
        </div>
        {strategy === "CUSTOM_SPLITS" ? (
          <div className="mt-2 space-y-2">
            <div className="flex flex-wrap gap-1">
              {[100, 200, 400, 500, 1000, 5000].map((step) => (
                <button
                  key={step}
                  type="button"
                  className="rounded border px-2 py-0.5 text-xs"
                  onClick={() => {
                    const distance = Number(pacerDistance);
                    const seconds = parseClock(customTime);
                    if (!(distance > 0) || !seconds) return;
                    setSplitText(evenIntervals(distance, seconds, step).map((item) => `${item.distanceMeters}=${item.timeSeconds}`).join("\n"));
                    setSplitError(null);
                  }}
                >
                  {step} m
                </button>
              ))}
            </div>
            <textarea className="h-24 w-full rounded border px-2 py-1 text-xs" value={splitText} onChange={(event) => setSplitText(event.target.value)} aria-label="Egendefinerte intervaller" placeholder="100=20" />
            <button
              type="button"
              className="rounded border px-2 py-1 text-xs"
              onClick={() => {
                const distance = Number(pacerDistance);
                const seconds = parseClock(customTime);
                const intervals = splitText.split(/[\n,;]+/).map((part) => part.trim()).filter(Boolean).map((part) => {
                  const [distancePart, timePart] = part.split("=");
                  return { distanceMeters: Number(distancePart), timeSeconds: Number(timePart) };
                });
                const result = seconds ? customSplitSamples(intervals, distance, seconds) : { samples: null, error: "Ugyldig sluttid." };
                setSplitError(result.error);
                if (!result.error) setPacerOn(true);
              }}
            >
              Bruk intervaller
            </button>
            {splitError ? <p className="text-xs text-rose-800">{splitError}</p> : null}
          </div>
        ) : null}
        {strategy === "HISTORICAL_PACING" ? <p className="mt-2 text-xs text-slate-600">Historisk disponering er en matematisk skalering av tidligere passeringstider, ikke en fysiologisk optimal plan.</p> : null}
        <p className="mt-2">Måltempo {targetDistance > 0 && targetSeconds ? formatPace(targetDistance / targetSeconds) : "—"}</p>
        {activityShorter ? <p>Aktiviteten er kortere enn måldistansen og telles ikke som fullført mål.</p> : null}
        <p>Gjenstående distanse: {activityShorter ? "—" : remainingDistance === null ? "—" : remainingDistance <= 0 ? "Mål nådd" : `${Math.round(remainingDistance)} m`}</p>
        <p>
          Nødvendig tempo <InfoTooltip metric="replay_required_pace" />{" "}
          {activityShorter ? "—" : remainingDistance !== null && remainingDistance <= 0 ? "Mål nådd" : remainingTime !== null && remainingTime <= 0 && remainingDistance !== null && remainingDistance > 0 ? "Måltid overskredet" : needPace === null ? "—" : formatPace(1000 / needPace)}
        </p>
        {Math.abs(targetDistance - 600) < 0.5 && targetSeconds ? <SixHundred reference={reference} targetSeconds={targetSeconds} /> : null}
        {Math.abs(targetDistance - HALF_MARATHON_METERS) < 0.5 ? <HalfSplits reference={reference} targetSeconds={targetSeconds} /> : null}
      </section>

      {snapshot.state === "FINISHED" ? (
        <section className="rounded-lg border border-slate-200 bg-white p-3 text-sm">
          <h2 className="font-medium">Oppsummering</h2>
          <p>{summaryText(participants, reference)}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <button type="button" className="rounded border px-2 py-1" onClick={() => { engine.seek(0); engine.play(); }}>Spill av igjen</button>
            <button type="button" className="rounded border px-2 py-1" onClick={() => setExtraIds([])}>Velg andre konkurrenter</button>
            <Link className="rounded border px-2 py-1" href={`/activities/${activityId}`}>Åpne differanseanalyse</Link>
            <Link className="rounded border px-2 py-1" href="/segmenter">Vis segmenter</Link>
          </div>
        </section>
      ) : null}
    </div>
  );
}

function summaryText(participants: ReplayParticipant[], reference: ReplayParticipant): string {
  const others = participants.filter((item) => item.id !== reference.id);
  if (others.length === 0) return `Referansen fullførte ${formatClock(reference.durationSeconds)}.`;
  const parts = others.map((item) => {
    const delta = item.durationSeconds - reference.durationSeconds;
    if (item.distanceMeters + 5 < reference.distanceMeters || reference.distanceMeters + 5 < item.distanceMeters) {
      return `${item.label} har annen distanse og sammenlignes ikke på sluttid`;
    }
    if (delta > 1) return `${formatClock(delta)} raskere enn ${item.label}`;
    if (delta < -1) return `${formatClock(Math.abs(delta))} bak ${item.label}`;
    return `samme tid som ${item.label}`;
  });
  return `Referansen var ${parts.join(" og ")}.`;
}

const ReplayMap = memo(function ReplayMap({
  participants,
  engine,
  follow,
  followId,
}: {
  participants: ReplayParticipant[];
  engine: ReplayEngine;
  follow: string;
  followId: string | null;
}) {
  const width = 640;
  const height = 320;
  const svgRef = useRef<SVGSVGElement>(null);
  const projected = useMemo(() => participants.map((participant) => {
    const coords = participant.samples.filter((sample) => sample.latitude !== null && sample.longitude !== null);
    const step = Math.max(1, Math.ceil(coords.length / 1500));
    const drawn = coords.filter((_, index) => index % step === 0 || index === coords.length - 1);
    return { participant, coords: drawn };
  }), [participants]);
  const bounds = useMemo(() => {
    const all = projected.flatMap((item) => item.coords);
    if (all.length < 2) return null;
    const lats = all.map((sample) => sample.latitude as number);
    const lons = all.map((sample) => sample.longitude as number);
    return { minLat: Math.min(...lats), maxLat: Math.max(...lats), minLon: Math.min(...lons), maxLon: Math.max(...lons) };
  }, [projected]);
  const project = useCallback((lat: number, lon: number) => {
    if (!bounds) return [0, 0] as const;
    const x = ((lon - bounds.minLon) / Math.max(bounds.maxLon - bounds.minLon, 1e-6)) * (width - 24) + 12;
    const y = ((bounds.maxLat - lat) / Math.max(bounds.maxLat - bounds.minLat, 1e-6)) * (height - 24) + 12;
    return [x, y] as const;
  }, [bounds]);
  const paths = useMemo(() => projected.map(({ participant, coords }) => ({
    id: participant.id,
    color: participant.color,
    reference: participant.isReference,
    label: participant.label,
    d: coords.map((sample, index) => {
      const [x, y] = project(sample.latitude as number, sample.longitude as number);
      return `${index === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" "),
  })), [projected, project]);

  useEffect(() => {
    const paint = () => {
      const svg = svgRef.current;
      if (!svg || !bounds) return;
      let focus: readonly [number, number] | null = null;
      participants.forEach((participant) => {
        const now = pointAtTime(participant.samples, Math.min(engine.playbackTime, participant.durationSeconds));
        const marker = svg.querySelector(`[data-marker="${participant.id}"]`);
        const label = svg.querySelector(`[data-label="${participant.id}"]`);
        if (!marker || now?.latitude == null || now.longitude == null) return;
        const [x, y] = project(now.latitude, now.longitude);
        marker.setAttribute("cx", String(x));
        marker.setAttribute("cy", String(y));
        if (label) {
          label.setAttribute("x", String(x + 8));
          label.setAttribute("y", String(y - 8));
        }
        if (follow !== "route" && participant.id === followId) focus = [x, y];
      });
      svg.setAttribute("viewBox", focus ? `${focus[0] - 90} ${focus[1] - 50} 180 100` : `0 0 ${width} ${height}`);
    };
    paint();
    return engine.subscribe(paint);
  }, [participants, engine, follow, followId, bounds, project]);

  if (!bounds) return <p className="rounded-lg border border-dashed p-4 text-sm text-slate-600">Ingen GPS-spor å vise. Distansebasert sammenligning kan fortsatt brukes.</p>;
  const start = projected[0]?.coords[0];
  const end = projected[0]?.coords[projected[0].coords.length - 1];
  return (
    <svg ref={svgRef} viewBox={`0 0 ${width} ${height}`} className="h-72 w-full max-w-full rounded-lg border border-slate-200 bg-slate-50" role="img" aria-label="Avspillingskart">
      {paths.map((path) => (
        <g key={path.id}>
          <path d={path.d} fill="none" stroke={path.color} strokeWidth={path.reference ? 3 : 2} opacity={0.45} />
          <circle data-marker={path.id} r={6} fill={path.color} />
          <text data-label={path.id} fontSize={10} fill={path.color}>{path.label}</text>
        </g>
      ))}
      {start ? <circle cx={project(start.latitude as number, start.longitude as number)[0]} cy={project(start.latitude as number, start.longitude as number)[1]} r={4} fill="#0f172a" /> : null}
      {end ? <rect x={project(end.latitude as number, end.longitude as number)[0] - 4} y={project(end.latitude as number, end.longitude as number)[1] - 4} width={8} height={8} fill="#0f172a" /> : null}
    </svg>
  );
});

const ReplayChart = memo(function ReplayChart({
  title,
  data,
  dataKey,
  duration,
  engine,
  onSeek,
}: {
  title: string;
  data: Array<Record<string, number | null>>;
  dataKey: string;
  duration: number;
  engine: ReplayEngine;
  onSeek: (time: number) => void;
}) {
  const markerRef = useRef<HTMLDivElement>(null);
  const { hoverKey, clearHover, onMouseMove } = useChartHover();
  useEffect(() => {
    const paint = () => {
      if (!markerRef.current || !(duration > 0)) return;
      markerRef.current.style.left = `${Math.min(100, Math.max(0, (engine.playbackTime / duration) * 100))}%`;
    };
    paint();
    return engine.subscribe(paint);
  }, [duration, engine]);
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-2">
      <h2 className="text-sm font-medium">{title}</h2>
      <div className="relative h-40" onMouseLeave={clearHover}>
        <div ref={markerRef} className="pointer-events-none absolute bottom-6 top-2 z-10 w-px bg-slate-900" />
        <ResponsiveContainer>
          <LineChart
            data={data}
            onMouseMove={onMouseMove}
            onClick={(state) => {
              const label = state?.activeLabel;
              const time = typeof label === "number" ? label : Number(label);
              if (Number.isFinite(time)) onSeek(time);
            }}
          >
            <CartesianGrid strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="time" tickFormatter={(value) => formatClock(Number(value))} minTickGap={24} />
            <YAxis width={48} />
            <Tooltip labelFormatter={(value) => formatClock(Number(value))} />
            <Line type="monotone" dataKey={dataKey} stroke="#2563eb" dot={false} isAnimationActive={false} connectNulls={false} />
            <ChartHoverGuide
              hoverKey={hoverKey != null && Number.isFinite(Number(hoverKey)) ? Number(hoverKey) : hoverKey}
              plotLeft={48}
              lines={(() => {
                const time = hoverKey != null ? Number(hoverKey) : NaN;
                const row = data.find((item) => item.time === time) || data.reduce<Record<string, number | null> | undefined>((closest, item) => {
                  if (typeof item.time !== "number") return closest;
                  if (!closest || typeof closest.time !== "number") return item;
                  return Math.abs(item.time - time) < Math.abs(closest.time - time) ? item : closest;
                }, undefined);
                const value = row?.[dataKey];
                if (!row || typeof row.time !== "number") return [];
                return [
                  { text: formatClock(row.time), color: "#0f172a" },
                  { text: `${title}: ${typeof value === "number" ? value.toFixed(1) : "—"}`, color: "#2563eb" },
                ];
              })()}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
});

function SixHundred({ reference, targetSeconds }: { reference: ReplayParticipant; targetSeconds: number }) {
  const weakGps = reference.samples.some((sample) => sample.qualityFlags.includes("MISSING_GPS"));
  return (
    <div className="mt-2">
      {weakGps ? <p className="text-xs text-amber-800">GPS-kvaliteten er svak, så korte passeringstider er usikre.</p> : null}
      <table className="mt-2 w-full text-left text-xs">
        <thead><tr><th>Passering</th><th>Plan</th><th>Faktisk</th><th>Differanse</th><th>Siste 100 m</th><th>Fart</th><th>Kadens</th></tr></thead>
        <tbody>
          {[100, 200, 300, 400, 500, 600].map((distance) => {
            const planned = (targetSeconds * distance) / 600;
            const actual = reference.distanceMeters + 1 < distance ? null : timeAtDistance(reference.samples, distance);
            const previous = distance === 100 ? timeAtDistance(reference.samples, 0) ?? 0 : timeAtDistance(reference.samples, distance - 100);
            const split = actual !== null && previous !== null ? actual - previous : null;
            const point = actual === null ? null : pointAtTime(reference.samples, actual);
            return (
              <tr key={distance}>
                <td>{distance} m</td>
                <td>{formatClock(planned)}</td>
                <td>{formatClock(actual)}</td>
                <td>{actual === null ? "—" : formatTimeLead(planned - actual)}</td>
                <td>{formatClock(split)}</td>
                <td>{formatPace(split && split > 0 ? 100 / split : null)}</td>
                <td>{point?.cadence == null ? "—" : Math.round(point.cadence)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function HalfSplits({ reference, targetSeconds }: { reference: ReplayParticipant; targetSeconds: number | null }) {
  const marks = [1000, 3000, 5000, 10000, 10548.75, 15000, 18000, 20000, HALF_MARATHON_METERS];
  const shorter = reference.distanceMeters + 5 < HALF_MARATHON_METERS;
  return (
    <div className="mt-2 text-xs">
      {shorter ? <p>Aktiviteten er kortere enn halvmaraton og vises ikke som fullført.</p> : null}
      <ul>
        {marks.map((distance) => {
          const planned = targetSeconds ? (targetSeconds * distance) / HALF_MARATHON_METERS : null;
          const actual = reference.distanceMeters + 1 < distance ? null : timeAtDistance(reference.samples, distance);
          return (
            <li key={distance}>
              {distance} m: plan {formatClock(planned)}, faktisk {actual === null ? "Ikke fullført" : formatClock(actual)}
              {actual !== null && planned !== null ? `, buffer ${formatTimeLead(planned - actual)}` : ""}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
