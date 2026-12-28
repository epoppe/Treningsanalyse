import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { api } from '../utils/api';

/**
 * Query keys for health data
 */
export const healthKeys = {
  all: ['health'] as const,
  hrv: (startDate: string, endDate: string) =>
    [...healthKeys.all, 'hrv', startDate, endDate] as const,
  bodyBattery: (startDate: string, endDate: string) =>
    [...healthKeys.all, 'bodyBattery', startDate, endDate] as const,
  bodyBatteryOverview: (startDate: string, endDate: string) =>
    [...healthKeys.all, 'bodyBatteryOverview', startDate, endDate] as const,
  bodyBatteryStatistics: () => [...healthKeys.all, 'bodyBatteryStatistics'] as const,
  sleep: (startDate: string, endDate: string) =>
    [...healthKeys.all, 'sleep', startDate, endDate] as const,
  stress: (startDate: string, endDate: string) =>
    [...healthKeys.all, 'stress', startDate, endDate] as const,
};

export interface HrvRangeRow {
  date?: string;
  last_night_avg?: number | null;
  [key: string]: unknown;
}

export interface StressRangeRow {
  date: string;
  stress_level: number | null;
  total_time: number | null;
  stress_time: number | null;
  rest_time: number | null;
  low_stress_time: number | null;
  medium_stress_time: number | null;
  high_stress_time: number | null;
}

/**
 * Hook for å hente HRV-data for en periode
 */
export function useHrvData(startDate: string, endDate: string, enabled: boolean = true) {
  return useQuery({
    queryKey: healthKeys.hrv(startDate, endDate),
    queryFn: async ({ signal }) => {
      const data = await api.getHrvRange(startDate, endDate, signal);
      // Backend returnerer en flat array, men komponenten forventer { hrv_data: [...] }
      if (Array.isArray(data)) {
        return {
          hrv_data: data.map((item: HrvRangeRow) => ({
            ...item,
            date: item.date?.split('T')[0] || item.date,
          })),
          total_records: data.length,
        };
      }
      return data;
    },
    enabled: enabled && !!startDate && !!endDate,
    staleTime: 10 * 60 * 1000,
    retry: 1,
    placeholderData: keepPreviousData,
  });
}

/**
 * Hook for å hente Body Battery-data for en periode
 */
export function useBodyBatteryData(startDate: string, endDate: string, enabled: boolean = true) {
  return useQuery({
    queryKey: healthKeys.bodyBattery(startDate, endDate),
    queryFn: ({ signal }) => api.getBodyBatteryRange(startDate, endDate, signal),
    enabled: enabled && !!startDate && !!endDate,
    staleTime: 10 * 60 * 1000,
    retry: 1,
    placeholderData: keepPreviousData,
  });
}

export function useBodyBatteryOverview(startDate: string, endDate: string, enabled: boolean = true) {
  return useQuery({
    queryKey: healthKeys.bodyBatteryOverview(startDate, endDate),
    queryFn: ({ signal }) => api.getBodyBatteryData(startDate, endDate, signal),
    enabled: enabled && !!startDate && !!endDate,
    staleTime: 10 * 60 * 1000,
    retry: 1,
    placeholderData: keepPreviousData,
  });
}

export function useBodyBatteryStatistics(enabled: boolean = true) {
  return useQuery({
    queryKey: healthKeys.bodyBatteryStatistics(),
    queryFn: ({ signal }) => api.getBodyBatteryStatistics(signal),
    enabled,
    staleTime: 10 * 60 * 1000,
    retry: 1,
  });
}

/**
 * Hook for å hente søvndata for en periode
 */
export function useSleepData(startDate: string, endDate: string, enabled: boolean = true) {
  return useQuery({
    queryKey: healthKeys.sleep(startDate, endDate),
    queryFn: ({ signal }) => api.getSleepRange(startDate, endDate, signal),
    enabled: enabled && !!startDate && !!endDate,
    staleTime: 10 * 60 * 1000,
    retry: 1,
    placeholderData: keepPreviousData,
  });
}

/**
 * Hook for å hente stressdata for en periode
 */
export function useStressData(startDate: string, endDate: string, enabled: boolean = true) {
  return useQuery({
    queryKey: healthKeys.stress(startDate, endDate),
    queryFn: ({ signal }) => api.getStressRange(startDate, endDate, signal) as Promise<StressRangeRow[]>,
    enabled: enabled && !!startDate && !!endDate,
    staleTime: 10 * 60 * 1000,
    retry: 1,
    placeholderData: keepPreviousData,
  });
}
