import type {
  EasyVolumeSpeedResponsePayload,
  IntervalSourceSummary,
  LoadSpeedResponsePayload,
  ManualSessionReviewSummary,
  SpeedResponseBlock,
  ThresholdSpeedResponsePayload,
  Vo2SpeedResponsePayload,
} from "@/types/analysis";

export type TrainingResponseVariableId = "load" | "threshold" | "thresholdTime" | "vo2" | "easy" | "long";

export const RHO_CHANGE_MARK = 0.2;
export const SIGN_CHANGE_MIN_ABS_RHO = 0.1;

export type BlockValidity = "valid" | "threshold_valid" | "vo2_valid" | "easy_volume_valid" | "threshold_time_valid" | "high_intensity_work_valid";

export interface BlockSetComparison {
  identical: boolean;
  sharedCount: number;
  addedCount: number;
  removedCount: number;
}

export interface DiagnosticGroup<T> {
  source: string;
  summary: T;
}

export function basisLabel(manual: boolean, fit: boolean) {
  if (manual && fit) return "Dine vurderinger og FIT-reservekilde er aktivert";
  if (manual) return "Automatisk klassifisering med dine vurderinger";
  if (fit) return "Automatisk klassifisering med FIT-reservekilde";
  return "Automatisk klassifisering";
}

export function blockIdentity(block: SpeedResponseBlock) {
  return [block.start_date, block.end_date, block.load_start || "", block.load_end || ""].join("|");
}

export function includedBlockIds(blocks: SpeedResponseBlock[] | undefined, validity: BlockValidity) {
  return (blocks || [])
    .filter((block) => block[validity] === true)
    .map((block) => blockIdentity(block))
    .sort();
}

export function compareBlockSets(baselineIds: string[], selectedIds: string[]): BlockSetComparison {
  const baseline = new Set(baselineIds);
  const selected = new Set(selectedIds);
  const sharedCount = baselineIds.filter((id) => selected.has(id)).length;
  const addedCount = selectedIds.filter((id) => !baseline.has(id)).length;
  const removedCount = baselineIds.filter((id) => !selected.has(id)).length;
  return {
    identical: addedCount === 0 && removedCount === 0,
    sharedCount,
    addedCount,
    removedCount,
  };
}

export function correlationDelta(
  baselineRho: number | null | undefined,
  selectedRho: number | null | undefined,
  baselineValid: boolean,
  selectedValid: boolean,
) {
  if (!baselineValid || !selectedValid || baselineRho == null || selectedRho == null) return null;
  return selectedRho - baselineRho;
}

export function sensitivityNotes(input: {
  baselineRho: number;
  selectedRho: number;
  baselineStable: boolean | null;
  selectedStable: boolean | null;
  blocksIdentical: boolean | null;
}) {
  const notes: string[] = [];
  const delta = input.selectedRho - input.baselineRho;
  if (Math.abs(delta) >= RHO_CHANGE_MARK) {
    notes.push("Sammenhengen endres når analysegrunnlaget endres.");
  }
  const signChanged = Math.sign(input.baselineRho) !== Math.sign(input.selectedRho)
    && input.baselineRho !== 0
    && input.selectedRho !== 0;
  if (
    signChanged
    && Math.abs(input.baselineRho) >= SIGN_CHANGE_MIN_ABS_RHO
    && Math.abs(input.selectedRho) >= SIGN_CHANGE_MIN_ABS_RHO
  ) {
    notes.push("Sammenhengen skifter retning.");
  }
  if (
    input.baselineStable != null
    && input.selectedStable != null
    && input.baselineStable !== input.selectedStable
  ) {
    if (input.selectedStable === false) {
      notes.push("Resultatet er mer følsomt for enkeltperioder med det valgte datagrunnlaget.");
    } else {
      notes.push("Retningsstabiliteten er endret mellom analysene.");
    }
  }
  if (input.blocksIdentical === false) {
    notes.push("Analysene inkluderer forskjellige perioder.");
  }
  return notes;
}

function manualKey(summary: ManualSessionReviewSummary) {
  return [
    summary.reviewed_activity_count,
    summary.confirmed_activity_count,
    summary.corrected_activity_count,
    summary.classification_changed_count,
    summary.manual_review_coverage_pct,
    summary.manual_classified_without_thresholds_count,
  ].join("|");
}

function fitKey(summary: IntervalSourceSummary) {
  return [
    summary.evaluated_activity_count,
    summary.fit_fallback_attempted_count,
    summary.fit_fallback_used_count,
    summary.fit_unavailable_count,
    summary.fit_quality_rejected_count,
    summary.fit_processing_error_count,
  ].join("|");
}

export function groupManualSummaries(
  entries: Array<{ source: string; summary?: ManualSessionReviewSummary }>,
): DiagnosticGroup<ManualSessionReviewSummary>[] {
  const groups: DiagnosticGroup<ManualSessionReviewSummary>[] = [];
  for (const entry of entries) {
    if (!entry.summary) continue;
    const existing = groups.find((group) => manualKey(group.summary) === manualKey(entry.summary as ManualSessionReviewSummary));
    if (existing) {
      existing.source = `${existing.source}, ${entry.source}`;
    } else {
      groups.push({ source: entry.source, summary: entry.summary });
    }
  }
  return groups;
}

export function groupFitSummaries(
  entries: Array<{ source: string; summary?: IntervalSourceSummary }>,
): DiagnosticGroup<IntervalSourceSummary>[] {
  const groups: DiagnosticGroup<IntervalSourceSummary>[] = [];
  for (const entry of entries) {
    if (!entry.summary) continue;
    const existing = groups.find((group) => fitKey(group.summary) === fitKey(entry.summary as IntervalSourceSummary));
    if (existing) {
      existing.source = `${existing.source}, ${entry.source}`;
    } else {
      groups.push({ source: entry.source, summary: entry.summary });
    }
  }
  return groups;
}

export function loadBlockIds(payload?: LoadSpeedResponsePayload | null) {
  return includedBlockIds(payload?.blocks, "valid");
}

export function validityFor(id: TrainingResponseVariableId): BlockValidity {
  if (id === "threshold") return "threshold_valid";
  if (id === "vo2") return "vo2_valid";
  if (id === "easy" || id === "long") return "easy_volume_valid";
  if (id === "thresholdTime") return "threshold_time_valid";
  return "valid";
}

export function blocksFor(
  id: TrainingResponseVariableId,
  load?: LoadSpeedResponsePayload,
  threshold?: ThresholdSpeedResponsePayload,
  vo2?: Vo2SpeedResponsePayload,
  easy?: EasyVolumeSpeedResponsePayload,
  thresholdTime?: { blocks?: SpeedResponseBlock[] } | null,
): SpeedResponseBlock[] | undefined {
  if (id === "load") return load?.blocks;
  if (id === "threshold") return threshold?.blocks;
  if (id === "vo2") return vo2?.blocks;
  if (id === "thresholdTime") return thresholdTime?.blocks;
  return easy?.blocks;
}
