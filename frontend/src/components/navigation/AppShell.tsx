"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  BarChart3,
  CalendarDays,
  ChevronDown,
  Home,
  MoreHorizontal,
  X,
} from "lucide-react";
import { cn } from "@/lib/utils";
import {
  MORE_GROUPS,
  PRIMARY_NAV,
  isMoreItemActive,
  resolveNavArea,
} from "@/content/navigation";
import { SyncNowBar } from "@/components/sync/SyncNowBar";

const ICONS = {
  today: Home,
  plan: CalendarDays,
  activities: Activity,
  analyse: BarChart3,
} as const;

function NavLink({
  href,
  label,
  icon: Icon,
  active,
}: {
  href: string;
  label: string;
  icon?: React.ComponentType<{ className?: string }>;
  active: boolean;
}) {
  return (
    <Link
      href={href}
      prefetch
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex items-center gap-2 rounded-lg px-3 py-2 text-sm transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900",
        active
          ? "bg-slate-900 text-white"
          : "text-slate-600 hover:bg-slate-100 hover:text-slate-900",
      )}
    >
      {Icon ? <Icon className="h-4 w-4" aria-hidden /> : null}
      <span>{label}</span>
    </Link>
  );
}

function MoreNavLinks({
  pathname,
  onNavigate,
}: {
  pathname: string;
  onNavigate?: () => void;
}) {
  return (
    <div className="space-y-4">
      {MORE_GROUPS.map((group) => (
        <section key={group.id} aria-labelledby={`more-${group.id}`}>
          <h3 id={`more-${group.id}`} className="px-3 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            {group.title}
          </h3>
          <ul className="mt-1 space-y-1">
            {group.items.map((item) => {
              const active = isMoreItemActive(pathname, item.href);
              return (
                <li key={item.id}>
                  <Link
                    href={item.href}
                    prefetch
                    onClick={onNavigate}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "block rounded-md px-3 py-2 text-sm text-slate-700 hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900",
                      active && "bg-slate-100 font-medium text-slate-900",
                    )}
                  >
                    <span>{item.label}</span>
                    {item.description ? <span className="mt-0.5 block text-xs font-normal text-slate-500">{item.description}</span> : null}
                  </Link>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}

function useModalFocus(open: boolean, containerRef: React.RefObject<HTMLElement>, restoreRef: React.RefObject<HTMLElement>, onClose: () => void) {
  useEffect(() => {
    if (!open) return;
    const container = containerRef.current;
    const previouslyFocused = restoreRef.current;
    const focusable = () =>
      Array.from(
        container?.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), textarea, input, select, [tabindex]:not([tabindex="-1"])',
        ) || [],
      );
    const first = focusable()[0];
    first?.focus();
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }
      if (event.key !== "Tab") return;
      const items = focusable();
      if (!items.length) return;
      const firstItem = items[0];
      const lastItem = items[items.length - 1];
      if (event.shiftKey && document.activeElement === firstItem) {
        event.preventDefault();
        lastItem.focus();
      } else if (!event.shiftKey && document.activeElement === lastItem) {
        event.preventDefault();
        firstItem.focus();
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previousOverflow;
      previouslyFocused?.focus();
    };
  }, [containerRef, onClose, open, restoreRef]);
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/";
  const area = resolveNavArea(pathname);
  const [moreOpen, setMoreOpen] = useState(false);
  const [mobileMoreOpen, setMobileMoreOpen] = useState(false);
  const moreMenuRef = useRef<HTMLDivElement>(null);
  const mobileDialogRef = useRef<HTMLDivElement>(null);
  const mobileMoreButtonRef = useRef<HTMLButtonElement>(null);
  const moreActive = area === "more";

  useModalFocus(mobileMoreOpen, mobileDialogRef, mobileMoreButtonRef, () => setMobileMoreOpen(false));

  useEffect(() => {
    if (!moreOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMoreOpen(false);
    };
    const onPointerDown = (event: MouseEvent) => {
      if (moreMenuRef.current && !moreMenuRef.current.contains(event.target as Node)) {
        setMoreOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("mousedown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("mousedown", onPointerDown);
    };
  }, [moreOpen]);

  useEffect(() => {
    setMobileMoreOpen(false);
    setMoreOpen(false);
  }, [pathname]);

  const primaryActive = useMemo(
    () => ({
      today: area === "today",
      plan: area === "plan",
      activities: area === "activities",
      analyse: area === "analyse",
    }),
    [area],
  );

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="sticky top-0 z-40 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-3 py-2 md:px-4">
          <div className="min-w-0">
            <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
              Treningscockpit
            </p>
            <p className="truncate text-sm font-semibold text-slate-900">Treningsanalyse</p>
          </div>

          <nav className="hidden items-center gap-1 md:flex" aria-label="Hovednavigasjon">
            {PRIMARY_NAV.map((item) => (
              <NavLink
                key={item.id}
                href={item.href}
                label={item.label}
                icon={ICONS[item.id as keyof typeof ICONS]}
                active={primaryActive[item.id as keyof typeof primaryActive]}
              />
            ))}
            <div className="relative" ref={moreMenuRef}>
              <button
                type="button"
                aria-expanded={moreOpen}
                aria-haspopup="true"
                aria-controls="desktop-more-menu"
                aria-current={moreActive ? "page" : undefined}
                onClick={() => setMoreOpen((open) => !open)}
                className={cn(
                  "flex items-center gap-1 rounded-lg px-3 py-2 text-sm transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900",
                  moreActive || moreOpen
                    ? "bg-slate-900 text-white"
                    : "text-slate-600 hover:bg-slate-100",
                )}
              >
                Mer
                <ChevronDown className={cn("h-4 w-4 transition", moreOpen && "rotate-180")} />
              </button>
              {moreOpen ? (
                <div
                  id="desktop-more-menu"
                  role="menu"
                  className="absolute right-0 top-full z-50 mt-1 max-h-[70vh] w-72 overflow-y-auto rounded-xl border border-slate-200 bg-white p-2 shadow-lg"
                >
                  <MoreNavLinks pathname={pathname} onNavigate={() => setMoreOpen(false)} />
                </div>
              ) : null}
            </div>
          </nav>
        </div>
        <SyncNowBar />
      </header>

      <main className="mx-auto max-w-7xl px-3 pb-[calc(6.5rem+env(safe-area-inset-bottom))] pt-3 md:px-4 md:pb-6">{children}</main>

      <nav
        className="fixed inset-x-0 bottom-0 z-40 border-t border-slate-200 bg-white/95 pb-[env(safe-area-inset-bottom)] backdrop-blur md:hidden"
        aria-label="Mobilnavigasjon"
      >
        <div className="mx-auto grid max-w-lg grid-cols-5">
          {PRIMARY_NAV.map((item) => {
            const Icon = ICONS[item.id as keyof typeof ICONS];
            const active = primaryActive[item.id as keyof typeof primaryActive];
            return (
              <Link
                key={item.id}
                href={item.href}
                prefetch
                aria-current={active ? "page" : undefined}
                aria-label={item.label}
                className={cn(
                  "flex min-h-12 flex-col items-center justify-center gap-1 px-2 py-2 text-[10px] font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900",
                  active ? "text-slate-900" : "text-slate-500",
                )}
              >
                <Icon className="h-5 w-5" aria-hidden />
                {item.label}
              </Link>
            );
          })}
          <button
            ref={mobileMoreButtonRef}
            type="button"
            aria-expanded={mobileMoreOpen}
            aria-controls="mobile-more-menu"
            aria-label="Mer"
            aria-current={moreActive ? "page" : undefined}
            onClick={() => setMobileMoreOpen((open) => !open)}
            className={cn(
              "flex min-h-12 flex-col items-center justify-center gap-1 px-2 py-2 text-[10px] font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900",
              moreActive || mobileMoreOpen ? "text-slate-900" : "text-slate-500",
            )}
          >
            <MoreHorizontal className="h-5 w-5" aria-hidden />
            Mer
          </button>
        </div>
      </nav>

      {mobileMoreOpen ? (
        <div className="fixed inset-0 z-50 md:hidden" role="presentation">
          <button
            type="button"
            aria-label="Lukk meny"
            className="absolute inset-0 bg-slate-900/40"
            onClick={() => setMobileMoreOpen(false)}
          />
          <div
            ref={mobileDialogRef}
            id="mobile-more-menu"
            role="dialog"
            aria-modal="true"
            aria-label="Mer"
            className="absolute inset-x-0 bottom-0 max-h-[75vh] overflow-y-auto rounded-t-2xl border border-slate-200 bg-white p-4 pb-[calc(1.5rem+env(safe-area-inset-bottom))] shadow-xl"
          >
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Mer</h2>
              <button
                type="button"
                aria-label="Lukk"
                onClick={() => setMobileMoreOpen(false)}
                className="rounded-md p-2 text-slate-600 hover:bg-slate-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <MoreNavLinks pathname={pathname} onNavigate={() => setMobileMoreOpen(false)} />
          </div>
        </div>
      ) : null}
    </div>
  );
}
