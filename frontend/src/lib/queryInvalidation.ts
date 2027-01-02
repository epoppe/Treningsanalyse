import type { QueryClient } from "@tanstack/react-query";
import { activityKeys } from "@/hooks/useActivityQueries";
import { activitiesKeys } from "@/hooks/useActivities";
import { dataQualityKeys } from "@/hooks/useDataQuality";
import {
  comparableSessionsKeys,
  historicalSupportKeys,
  whatChangedKeys,
} from "@/hooks/useDashboard";
import { garminCoverageKeys } from "@/hooks/useGarminCoverage";
import { healthKeys } from "@/hooks/useHealthData";
import { healthTimelineKeys } from "@/hooks/useHealthTimeline";
import { planKeys } from "@/hooks/usePlan";
import { todayKeys } from "@/hooks/useTodayDashboard";

/** Helseserier, natt/døgn og datagrunnlag. Prefiks dekker alle datoer og perioder. */
export function invalidateHealthViews(queryClient: QueryClient) {
  void queryClient.invalidateQueries({ queryKey: healthKeys.all });
  void queryClient.invalidateQueries({ queryKey: healthTimelineKeys.all });
  void queryClient.invalidateQueries({ queryKey: ["data-quality", "analysis-basis"] });
}

export function invalidateAfterRepair(queryClient: QueryClient) {
  invalidateHealthViews(queryClient);
  void queryClient.invalidateQueries({ queryKey: dataQualityKeys.repairSummary });
  void queryClient.invalidateQueries({ queryKey: dataQualityKeys.overview });
  void queryClient.invalidateQueries({ queryKey: activityKeys.all });
  void queryClient.invalidateQueries({ queryKey: todayKeys.all });
  void queryClient.invalidateQueries({ queryKey: planKeys.all });
  void queryClient.invalidateQueries({ queryKey: ["analysis"] });
  void queryClient.invalidateQueries({ queryKey: ["records"] });
}

export function invalidateAfterSync(queryClient: QueryClient) {
  void queryClient.invalidateQueries({ queryKey: activityKeys.all });
  void queryClient.invalidateQueries({ queryKey: activityKeys.latest() });
  void queryClient.invalidateQueries({ queryKey: activitiesKeys.all });
  void queryClient.invalidateQueries({ queryKey: todayKeys.all });
  void queryClient.invalidateQueries({ queryKey: ["sync", "last"] });
  invalidateHealthViews(queryClient);
  void queryClient.invalidateQueries({ queryKey: whatChangedKeys.all });
  void queryClient.invalidateQueries({ queryKey: ["analysis"] });
  void queryClient.invalidateQueries({ queryKey: planKeys.all });
  void queryClient.invalidateQueries({ queryKey: ["records"] });
  void queryClient.invalidateQueries({ queryKey: ["adjustments"] });
  void queryClient.invalidateQueries({ queryKey: ["route-statistics"] });
  void queryClient.invalidateQueries({ queryKey: ["route-matches"] });
  void queryClient.invalidateQueries({ queryKey: ["segment-library"] });
  void queryClient.invalidateQueries({ queryKey: ["activity-segments"] });
  void queryClient.invalidateQueries({ queryKey: ["performance-history"] });
  void queryClient.invalidateQueries({ queryKey: ["recommendation-history"] });
  void queryClient.invalidateQueries({ queryKey: historicalSupportKeys.all });
  void queryClient.invalidateQueries({ queryKey: comparableSessionsKeys.all });
  void queryClient.invalidateQueries({ queryKey: garminCoverageKeys.all, refetchType: "none" });
  void queryClient.invalidateQueries({ queryKey: dataQualityKeys.overview });
}
