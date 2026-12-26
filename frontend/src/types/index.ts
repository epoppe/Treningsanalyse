// Definerer delte typer for hele applikasjonen for å unngå sirkulære avhengigheter.

export interface Activity {
  activityId: string;
  activityName?: string;
  activityType?: {
    typeKey?: string;
    parentTypeKey?: string;
  };
  averageHR?: number;
  maxHR?: number | null;
  averagePace?: number;
  totalAscent?: number | null;
  averageRunningCadenceInStepsPerMinute?: number;
  averageSpeed?: number;
  avgGradeAdjustedSpeed?: number | null;
  avgStrideLength?: number;
  calories?: number;
  distance?: number;
  duration?: number;
  startTimeLocal: string;
  vO2MaxValue?: number;
  vO2MaxPreciseValue?: number;
  negativeSplitPercent?: number;
  decouplingPercent?: number;
  trainingReadinessScore?: number;
  totalTrainingEffect?: number;
  totalAnaerobicTrainingEffect?: number;
  epoc?: number;  // Exercise Post Oxygen Consumption (kun fra juli 2021)
  trainingStressScore?: number;  // Training Stress Score (TSS) - beregnet for alle aktiviteter
  averagePowerWatts?: number;  // Gjennomsnittlig power i watt
  lactateThresholdSpeed?: number;  // Lactate threshold speed in m/s
  temperature?: number | null;
  details?: { [key: string]: any };
} 