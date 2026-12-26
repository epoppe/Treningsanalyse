import type { Activity } from "@/types";

/** Samme varmemodell som kontekstjusterte trender: 1 % per grad over 18 °C, maks 15 %. */
export const HEAT_PENALTY_START_C = 18;
export const HEAT_PENALTY_PER_C = 0.01;
export const MAX_HEAT_PENALTY = 0.15;
/** Stigningsjustert fart utenfor dette spennet mot registrert fart regnes som ugyldig. */
export const MIN_GRADE_SPEED_RATIO = 0.7;
export const MAX_GRADE_SPEED_RATIO = 2;

export function observedRunningEconomy(activity: Activity): number | null {
  if (!activity.averageSpeed || !activity.averageHR || activity.averageHR <= 0) {
    return null;
  }
  const economy = (activity.averageSpeed * 3.6 / activity.averageHR) * 100;
  return Number.isFinite(economy) ? economy : null;
}

export function heatAdjustedSpeedMps(speedMps: number, temperatureC: number): number {
  const heat = temperatureC - HEAT_PENALTY_START_C;
  if (heat <= 0) {
    return speedMps;
  }
  const factor = Math.min(MAX_HEAT_PENALTY, heat * HEAT_PENALTY_PER_C);
  return speedMps / (1 - factor);
}

/**
 * Løpsøkonomi der farten først er stigningsjustert, deretter temperaturjustert.
 * Mangler stigningsjustert fart eller temperatur, returneres null.
 */
export function gradeAndTemperatureAdjustedEconomy(activity: Activity): number | null {
  const gradeSpeed = activity.avgGradeAdjustedSpeed;
  const temperature = activity.temperature;
  if (
    gradeSpeed == null ||
    gradeSpeed <= 0 ||
    temperature == null ||
    !Number.isFinite(temperature) ||
    !activity.averageHR ||
    activity.averageHR <= 0
  ) {
    return null;
  }
  if (activity.averageSpeed && activity.averageSpeed > 0) {
    const ratio = gradeSpeed / activity.averageSpeed;
    if (ratio < MIN_GRADE_SPEED_RATIO || ratio > MAX_GRADE_SPEED_RATIO) {
      return null;
    }
  }
  const adjustedSpeed = heatAdjustedSpeedMps(gradeSpeed, temperature);
  const economy = (adjustedSpeed * 3.6 / activity.averageHR) * 100;
  return Number.isFinite(economy) ? economy : null;
}
