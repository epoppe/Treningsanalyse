"use client";

import { useMemo } from "react";
import type { PreparedPoint } from "@/utils/activityComparison";
import {
  DEFAULT_SMOOTHING_METERS,
  buildDistanceTrack,
  buildPairDeltas,
  computeTrackMetrics,
  downsampleSeries,
  pauseSeconds,
  sharedCommonDistanceMeters,
  type DistanceTrackPoint,
  type PairDeltaResult,
  type TrackMetrics,
} from "@/utils/activityComparisonDeltas";
import {
  DEFAULT_SEGMENT_METERS,
  buildSegments,
  type ComparisonSegment,
} from "@/utils/activityComparisonSegments";
import {
  buildQualityReport,
  summarizePair,
  type PairSummary,
  type QualityReport,
} from "@/utils/activityComparisonSummary";

export interface DeltaActivityInput {
  id: string;
  label: string;
  points: PreparedPoint[];
  distanceM: number | null;
  temperatureC: number | null;
  ascentM: number | null;
  activityType: string | null;
  date: string | null;
  decouplingPercent: number | null;
}

export interface ComparisonDeltaModel {
  tracks: Record<string, DistanceTrackPoint[]>;
  pairs: PairDeltaResult[];
  segments: ComparisonSegment[];
  summary: PairSummary | null;
  quality: QualityReport;
  sharedDistanceM: number | null;
  selectedPair: PairDeltaResult | null;
}

export function useComparisonDeltas({
  activities,
  referenceId,
  selectedComparisonId,
  smoothingM = DEFAULT_SMOOTHING_METERS,
  segmentLengthM = DEFAULT_SEGMENT_METERS,
  enabled,
}: {
  activities: DeltaActivityInput[];
  referenceId: string;
  selectedComparisonId: string | null;
  smoothingM?: number;
  segmentLengthM?: number;
  enabled: boolean;
}): ComparisonDeltaModel | null {
  const trackKey = activities.map((item) => `${item.id}:${item.points.length}:${item.points[0]?.elapsed ?? ""}:${item.points[item.points.length - 1]?.distanceM ?? ""}`).join("|");
  const metaKey = activities.map((item) => `${item.id}:${item.label}:${item.distanceM}:${item.temperatureC}:${item.ascentM}:${item.activityType}:${item.date}:${item.decouplingPercent}`).join("|");

  const tracks = useMemo(() => {
    if (!enabled) return {};
    return Object.fromEntries(activities.map((item) => [item.id, buildDistanceTrack(item.points)]));
  // trackKey changes when prepared points change. Visibility is intentionally excluded.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, trackKey]);

  const metrics = useMemo(() => {
    if (!enabled) return {} as Record<string, TrackMetrics>;
    return Object.fromEntries(Object.entries(tracks).map(([id, track]) => [id, computeTrackMetrics(track, smoothingM)]));
  }, [enabled, smoothingM, tracks]);

  return useMemo(() => {
    if (!enabled || activities.length < 2) return null;
    const referenceTrack = tracks[referenceId] ?? [];
    const comparisonIds = activities.map((item) => item.id).filter((id) => id !== referenceId);
    const sharedDistanceM = sharedCommonDistanceMeters(activities.map((item) => tracks[item.id] ?? []));
    const pairs = comparisonIds.flatMap((comparisonId) => {
      const pair = buildPairDeltas(
        referenceId,
        comparisonId,
        referenceTrack,
        tracks[comparisonId] ?? [],
        smoothingM,
        null,
        metrics[referenceId] && metrics[comparisonId]
          ? { reference: metrics[referenceId], comparison: metrics[comparisonId] }
          : undefined,
      );
      return pair ? [{
        ...pair,
        timeGainSeries: downsampleSeries(pair.timeGainSeries),
        hrDeltaSeries: downsampleSeries(pair.hrDeltaSeries),
        paceDeltaSeries: downsampleSeries(pair.paceDeltaSeries),
        efficiencyDeltaSeries: downsampleSeries(pair.efficiencyDeltaSeries),
      }] : [];
    });
    const selectedId = selectedComparisonId && selectedComparisonId !== referenceId
      ? selectedComparisonId
      : comparisonIds[0] ?? null;
    const selectedPair = pairs.find((pair) => pair.comparisonId === selectedId) ?? pairs[0] ?? null;
    const segments = selectedPair
      ? buildSegments(
        referenceTrack,
        tracks[selectedPair.comparisonId] ?? [],
        selectedPair.commonDistanceM,
        segmentLengthM,
        smoothingM,
        metrics[referenceId] && metrics[selectedPair.comparisonId]
          ? { reference: metrics[referenceId], comparison: metrics[selectedPair.comparisonId] }
          : undefined,
      )
      : [];
    const summary = selectedPair
      ? summarizePair(selectedPair, segments, referenceTrack, tracks[selectedPair.comparisonId] ?? [])
      : null;
    const quality = buildQualityReport(
      activities.map((item) => ({
        id: item.id,
        label: item.label,
        distanceM: item.distanceM,
        temperatureC: item.temperatureC,
        ascentM: item.ascentM,
        activityType: item.activityType,
        track: tracks[item.id] ?? [],
        pointsMissingHrShare: null,
        pauseSeconds: pauseSeconds(item.points),
      })),
      referenceId,
      sharedDistanceM,
    );
    return { tracks, pairs, segments, summary, quality, sharedDistanceM, selectedPair };
  // activities is read from the latest render, but hover must not rebuild deltas.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, metaKey, metrics, referenceId, segmentLengthM, selectedComparisonId, smoothingM, trackKey, tracks]);
}
