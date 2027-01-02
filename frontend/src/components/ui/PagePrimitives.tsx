"use client";

import { cn } from "@/lib/utils";

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: React.ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-center justify-between gap-2">
      <div className="min-w-0">
        {eyebrow ? (
          <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">{eyebrow}</p>
        ) : null}
        <h1 className="text-xl font-semibold tracking-tight text-slate-900 md:text-2xl">{title}</h1>
        {description ? <p className="text-sm text-slate-600">{description}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}

export function SectionHeader({ title, description }: { title: string; description?: string }) {
  return (
    <div className="space-y-1">
      <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
      {description ? <p className="text-sm text-slate-600">{description}</p> : null}
    </div>
  );
}

export function MetricCard({ label, value, hint }: { label: string; value: React.ReactNode; hint?: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-2.5 py-2 shadow-sm">
      <p className="text-xs text-slate-500">
        {label}
        {hint}
      </p>
      <p className="text-base font-semibold tabular-nums text-slate-900">{value}</p>
    </div>
  );
}

export function MetricGrid({ children }: { children: React.ReactNode }) {
  return <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">{children}</div>;
}

export function CompactSummary({
  summary,
  detailsLabel = "Vis detaljer",
  children,
}: {
  summary: React.ReactNode;
  detailsLabel?: string;
  children: React.ReactNode;
}) {
  return (
    <details className="rounded-lg border border-slate-200 bg-white px-3 py-2">
      <summary className="cursor-pointer text-sm text-slate-700">
        <span>{summary}</span>
        <span className="ml-2 font-medium text-slate-900 underline">{detailsLabel}</span>
      </summary>
      <div className="mt-2 text-sm text-slate-700">{children}</div>
    </details>
  );
}

export function StatusBadge({ children, tone = "neutral" }: { children: React.ReactNode; tone?: "neutral" | "warn" | "ok" }) {
  const styles = {
    neutral: "bg-slate-100 text-slate-700",
    warn: "bg-amber-100 text-amber-900",
    ok: "bg-emerald-100 text-emerald-800",
  };
  return <span className={cn("inline-flex rounded px-2 py-0.5 text-xs font-medium", styles[tone])}>{children}</span>;
}

export function QualityBadge({ label }: { label: string }) {
  return <StatusBadge>{label}</StatusBadge>;
}

export function EmptyState({ title, description }: { title: string; description?: string }) {
  return (
    <div className="rounded-lg border border-dashed border-slate-300 bg-white px-3 py-6 text-center" role="status">
      <p className="text-sm font-medium text-slate-800">{title}</p>
      {description ? <p className="mt-1 text-xs text-slate-500">{description}</p> : null}
    </div>
  );
}

export function ErrorState({ title, description, onRetry }: { title: string; description?: string; onRetry?: () => void }) {
  return (
    <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-3" role="alert">
      <p className="text-sm font-medium text-rose-800">{title}</p>
      {description ? <p className="mt-1 text-xs text-rose-700">{description}</p> : null}
      {onRetry ? (
        <button type="button" onClick={onRetry} className="mt-2 text-xs font-medium text-rose-700 underline">
          Prøv igjen
        </button>
      ) : null}
    </div>
  );
}

export function LoadingState({ label = "Laster…" }: { label?: string }) {
  return (
    <p className="text-sm text-slate-600" role="status">
      {label}
    </p>
  );
}

export function FilterBar({ children }: { children: React.ReactNode }) {
  return <div className="flex max-w-full flex-wrap items-end gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2">{children}</div>;
}

export function TabNavigation({
  tabs,
  value,
  onChange,
  label,
}: {
  tabs: Array<{ id: string; label: string }>;
  value: string;
  onChange: (id: string) => void;
  label: string;
}) {
  return (
    <div className="flex max-w-full gap-1 overflow-x-auto border-b border-slate-200" role="tablist" aria-label={label}>
      {tabs.map((tab) => {
        const selected = tab.id === value;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={selected}
            aria-current={selected ? "page" : undefined}
            className={cn(
              "-mb-px min-h-10 border-b-2 px-3 py-2 text-sm font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900",
              selected ? "border-slate-900 text-slate-900" : "border-transparent text-slate-500",
            )}
            onClick={() => onChange(tab.id)}
          >
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}

export function ExpandableSection({
  title,
  children,
  defaultOpen = false,
}: {
  title: string;
  children: React.ReactNode;
  defaultOpen?: boolean;
}) {
  return (
    <details className="rounded-xl border border-slate-200 bg-white px-4 py-3" open={defaultOpen}>
      <summary className="cursor-pointer text-sm font-semibold text-slate-900">{title}</summary>
      <div className="mt-2">{children}</div>
    </details>
  );
}

export function ResponsiveTable({ children }: { children: React.ReactNode }) {
  return <div className="max-w-full overflow-x-auto">{children}</div>;
}
