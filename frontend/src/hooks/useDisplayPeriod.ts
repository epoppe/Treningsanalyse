"use client";

import { useEffect, useMemo, useState } from "react";
import { useUrlState } from "@/hooks/useUrlState";
import { dayPeriodRange, monthPeriodRange, translatePeriod } from "@/lib/displayPeriod";

function rangeFromUrl(
  rawPeriod: string | null,
  from: string | null,
  to: string | null,
  vocabulary: "month" | "day",
  defaultPeriod: string,
  minDate: string,
) {
  if (from && to) return { period: "", start: from, end: to };
  const translated = translatePeriod(rawPeriod, vocabulary) || defaultPeriod;
  const range = vocabulary === "day" ? dayPeriodRange(translated) : monthPeriodRange(translated, new Date(), minDate);
  return { period: translated, start: range.start, end: range.end };
}

export function useDisplayPeriod(options: {
  vocabulary: "month" | "day";
  defaultPeriod: string;
  minDate?: string;
}) {
  const { get, pushParams, replaceParams, searchParams } = useUrlState();
  const minDate = options.minDate || "2020-01-01";
  const initial = useMemo(
    () => rangeFromUrl(get("period"), get("from") || get("start"), get("to") || get("end"), options.vocabulary, options.defaultPeriod, minDate),
    // First paint follows the URL. Later URL changes are synced below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  const [period, setPeriodState] = useState(initial.period);
  const [startDate, setStartDate] = useState(initial.start);
  const [endDate, setEndDate] = useState(initial.end);

  const query = searchParams.toString();
  useEffect(() => {
    const params = new URLSearchParams(query);
    const next = rangeFromUrl(
      params.get("period"),
      params.get("from") || params.get("start"),
      params.get("to") || params.get("end"),
      options.vocabulary,
      options.defaultPeriod,
      minDate,
    );
    setPeriodState(next.period);
    setStartDate(next.start);
    setEndDate(next.end);
  }, [minDate, options.defaultPeriod, options.vocabulary, query]);

  const setPeriod = (next: string) => {
    const range = options.vocabulary === "day" ? dayPeriodRange(next) : monthPeriodRange(next, new Date(), minDate);
    setPeriodState(next);
    setStartDate(range.start);
    setEndDate(range.end);
    pushParams({ period: next, from: null, to: null, start: null, end: null });
  };

  const setRange = (start: string, end: string) => {
    setPeriodState("");
    setStartDate(start);
    setEndDate(end);
    if (start && end) replaceParams({ period: null, from: start, to: end, start: null, end: null });
  };

  return {
    period,
    startDate,
    endDate,
    setPeriod,
    setRange,
    custom: !period,
  };
}
