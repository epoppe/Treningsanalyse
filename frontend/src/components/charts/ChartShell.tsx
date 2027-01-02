"use client";

import { useEffect, useId, useState, type ReactNode } from "react";
import { Maximize2, Minimize2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { CHART_HEIGHT } from "./chartTheme";

function ExpandChartButton({
  expanded,
  onToggle,
  controlsId,
}: {
  expanded: boolean;
  onToggle: () => void;
  controlsId: string;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={expanded}
      aria-controls={controlsId}
      className="inline-flex min-h-9 items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900"
    >
      {expanded ? <Minimize2 className="h-3.5 w-3.5" aria-hidden /> : <Maximize2 className="h-3.5 w-3.5" aria-hidden />}
      {expanded ? "Lukk utvidet graf" : "Utvid graf"}
    </button>
  );
}

function useChartExpand() {
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    if (expanded) document.body.style.overflow = "hidden";
    const resizeId = window.setTimeout(() => {
      window.dispatchEvent(new Event("resize"));
    }, 40);
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setExpanded(false);
    };
    if (expanded) window.addEventListener("keydown", onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.clearTimeout(resizeId);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [expanded]);
  return { expanded, setExpanded };
}

export function ChartShell({
  title,
  subtitle,
  children,
  controls,
  emptyMessage = "Ingen data å vise for denne perioden.",
  isEmpty = false,
  className,
  heightClassName = CHART_HEIGHT.primary,
  expandable = true,
}: {
  title?: string;
  subtitle?: string;
  children?: ReactNode;
  controls?: ReactNode;
  emptyMessage?: string;
  isEmpty?: boolean;
  className?: string;
  heightClassName?: string;
  expandable?: boolean;
}) {
  const plotId = useId();
  const { expanded, setExpanded } = useChartExpand();
  const showHeader = Boolean(title || controls || expandable);

  return (
    <>
      {expanded ? (
        <button
          type="button"
          aria-label="Lukk utvidet visning"
          className="fixed inset-0 z-40 bg-slate-900/40"
          onClick={() => setExpanded(false)}
        />
      ) : null}
      <section
        className={cn(
          "rounded-xl border border-slate-200 bg-white shadow-sm",
          expanded && "chart-expanded fixed inset-2 z-50 flex flex-col overflow-hidden md:inset-6",
          className,
        )}
      >
        {showHeader ? (
          <header className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 px-3 py-2">
            <div className="min-w-0">
              {title ? <h3 className="text-sm font-semibold text-slate-900">{title}</h3> : null}
              {subtitle ? <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p> : null}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {controls}
              {expandable && !isEmpty ? (
                <ExpandChartButton
                  expanded={expanded}
                  onToggle={() => setExpanded((value) => !value)}
                  controlsId={plotId}
                />
              ) : null}
            </div>
          </header>
        ) : null}
        <div
          id={plotId}
          className={cn(
            "chart-plot px-2 py-2 md:px-3",
            expanded ? "min-h-0 flex-1" : isEmpty ? "min-h-[72px]" : heightClassName,
          )}
        >
          {isEmpty ? (
            <p className="flex h-full items-center justify-center text-sm text-slate-500">
              {emptyMessage}
            </p>
          ) : (
            children
          )}
        </div>
      </section>
    </>
  );
}

/**
 * Legacy chart frame — visually aligned with ChartShell/cockpit cards.
 * Prefer ChartShell for new charts; this wrapper keeps existing call sites stable.
 */
export function LegacyChartFrame({
  title,
  subtitle,
  children,
  controls,
  className,
  height = "360px",
  expandable = true,
}: {
  title: string;
  subtitle?: string;
  children: ReactNode;
  controls?: ReactNode;
  className?: string;
  height?: string;
  expandable?: boolean;
}) {
  const plotId = useId();
  const { expanded, setExpanded } = useChartExpand();

  return (
    <>
      {expanded ? (
        <button
          type="button"
          aria-label="Lukk utvidet visning"
          className="fixed inset-0 z-40 bg-slate-900/40"
          onClick={() => setExpanded(false)}
        />
      ) : null}
      <section
        className={cn(
          "mb-3 rounded-xl border border-slate-200 bg-white shadow-sm",
          expanded && "chart-expanded fixed inset-2 z-50 mb-0 flex flex-col overflow-hidden md:inset-6",
          className,
        )}
        style={expanded ? undefined : { minHeight: height }}
      >
        <header className="border-b border-slate-100 px-3 py-2">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
              {subtitle ? <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p> : null}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {controls}
              {expandable ? (
                <ExpandChartButton
                  expanded={expanded}
                  onToggle={() => setExpanded((value) => !value)}
                  controlsId={plotId}
                />
              ) : null}
            </div>
          </div>
        </header>
        <div id={plotId} className={cn("chart-plot px-2 py-2 md:px-3", expanded && "min-h-0 flex-1")}>
          {children}
        </div>
      </section>
    </>
  );
}

export function LegacyChartToggle({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "min-h-9 rounded-md border px-3 py-1.5 text-sm transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900",
        active
          ? "border-slate-900 bg-slate-900 text-white"
          : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100",
      )}
    >
      {children}
    </button>
  );
}

export function LegacyInfoPanel({ children }: { children: ReactNode }) {
  return (
    <div className="mb-2 rounded-md border border-slate-100 bg-slate-50 px-3 py-1.5 text-sm text-slate-600">
      {children}
    </div>
  );
}
