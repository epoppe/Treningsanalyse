"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { metricExplanation } from "@/content/metricExplanations";

const VIEWPORT_PAD = 8;

function placeTooltip(trigger: DOMRect, tip: DOMRect) {
  const width = tip.width || 260;
  const height = tip.height || 80;
  let left = trigger.left + trigger.width / 2 - width / 2;
  let top = trigger.bottom + 6;
  if (left < VIEWPORT_PAD) left = VIEWPORT_PAD;
  if (left + width > window.innerWidth - VIEWPORT_PAD) {
    left = Math.max(VIEWPORT_PAD, window.innerWidth - width - VIEWPORT_PAD);
  }
  if (top + height > window.innerHeight - VIEWPORT_PAD) {
    top = Math.max(VIEWPORT_PAD, trigger.top - height - 6);
  }
  return { top, left };
}

export function InfoTooltip({
  metric,
  label,
  children,
  compact = false,
}: {
  metric: string;
  label?: string;
  children?: ReactNode;
  compact?: boolean;
}) {
  const explanation = metricExplanation(metric);
  const tooltipId = useId();
  const dialogId = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [coords, setCoords] = useState({ top: 0, left: 0 });
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pointerFocus = useRef(false);
  const openedByHover = useRef(false);
  const hasDetails = Boolean(
    explanation?.method || explanation?.interpretation || explanation?.limitations,
  );

  const cancelClose = () => {
    if (closeTimer.current) {
      clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  };

  const scheduleClose = () => {
    cancelClose();
    closeTimer.current = setTimeout(() => setOpen(false), 120);
  };

  useLayoutEffect(() => {
    if (!open) return;
    const trigger = buttonRef.current?.getBoundingClientRect();
    const tip = tipRef.current?.getBoundingClientRect();
    if (!trigger || !tip) return;
    setCoords(placeTooltip(trigger, tip));
  }, [open]);

  useEffect(() => {
    if (!open && !detailsOpen) return undefined;
    const update = () => {
      const trigger = buttonRef.current?.getBoundingClientRect();
      const tip = tipRef.current?.getBoundingClientRect();
      if (!trigger || !tip) return;
      setCoords(placeTooltip(trigger, tip));
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        setDetailsOpen(false);
      }
    };
    const onPointer = (event: MouseEvent | TouchEvent) => {
      const target = event.target as Node | null;
      if (buttonRef.current?.contains(target) || tipRef.current?.contains(target)) return;
      if (detailsOpen) return;
      setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("mousedown", onPointer);
    window.addEventListener("touchstart", onPointer);
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mousedown", onPointer);
      window.removeEventListener("touchstart", onPointer);
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
    };
  }, [open, detailsOpen]);

  if (!explanation) return null;

  return (
    <span className="relative inline-flex align-middle">
      <button
        ref={buttonRef}
        type="button"
        className={
          children
            ? "cursor-help border-b border-dotted border-slate-400 text-left font-semibold text-slate-900"
            : "ml-1 inline-flex h-6 w-6 min-h-6 min-w-6 items-center justify-center rounded-full border border-slate-300 bg-white text-[11px] font-semibold text-slate-600"
        }
        aria-label={label || `Forklaring: ${explanation.title}`}
        aria-expanded={open || detailsOpen}
        aria-controls={detailsOpen ? dialogId : tooltipId}
        aria-describedby={open ? tooltipId : undefined}
        onPointerDown={() => {
          pointerFocus.current = true;
        }}
        onClick={(event) => {
          event.preventDefault();
          event.stopPropagation();
          if (openedByHover.current) {
            openedByHover.current = false;
            setOpen(true);
            return;
          }
          setOpen((current) => !current);
        }}
        onMouseEnter={() => {
          if (typeof window !== "undefined" && window.matchMedia && !window.matchMedia("(hover: hover)").matches) {
            return;
          }
          cancelClose();
          openedByHover.current = true;
          setOpen(true);
        }}
        onMouseLeave={() => {
          openedByHover.current = false;
          scheduleClose();
        }}
        onFocus={() => {
          if (pointerFocus.current) {
            pointerFocus.current = false;
            return;
          }
          setOpen(true);
        }}
        onBlur={scheduleClose}
      >
        {children ?? "i"}
      </button>
      {hasDetails && !compact ? (
        <button
          type="button"
          className="ml-1 text-[11px] font-medium text-slate-700 underline"
          onClick={(event) => {
            event.preventDefault();
            event.stopPropagation();
            setDetailsOpen(true);
            setOpen(false);
          }}
        >
          Les mer
        </button>
      ) : null}
      {open && typeof document !== "undefined"
        ? createPortal(
            <div
              ref={tipRef}
              id={tooltipId}
              role="tooltip"
              className="fixed z-[80] max-w-[min(20rem,calc(100vw-1rem))] rounded-md border border-slate-200 bg-white px-3 py-2 text-left text-xs leading-5 text-slate-700 shadow-lg"
              style={{ top: coords.top, left: coords.left }}
              onMouseEnter={cancelClose}
              onMouseLeave={scheduleClose}
            >
              <p className="font-semibold text-slate-900">{explanation.title}</p>
              <p className="mt-1">{explanation.shortText || explanation.text}</p>
            </div>,
            document.body,
          )
        : null}
      {detailsOpen && typeof document !== "undefined"
        ? createPortal(
            <div className="fixed inset-0 z-[90] flex items-end justify-center bg-slate-900/40 p-4 sm:items-center">
              <div
                id={dialogId}
                role="dialog"
                aria-modal="true"
                aria-labelledby={`${dialogId}-title`}
                className="w-full max-w-md rounded-xl bg-white p-4 shadow-xl"
              >
                <h2 id={`${dialogId}-title`} className="text-base font-semibold text-slate-900">{explanation.title}</h2>
                <p className="mt-2 text-sm text-slate-700">{explanation.text}</p>
                {explanation.method ? <p className="mt-2 text-sm text-slate-700"><strong>Metode: </strong>{explanation.method}</p> : null}
                {explanation.interpretation ? <p className="mt-2 text-sm text-slate-700"><strong>Tolkning: </strong>{explanation.interpretation}</p> : null}
                {explanation.limitations ? <p className="mt-2 text-sm text-slate-700"><strong>Begrensninger: </strong>{explanation.limitations}</p> : null}
                {explanation.dataRequirements ? <p className="mt-2 text-sm text-slate-700"><strong>Datagrunnlag: </strong>{explanation.dataRequirements}</p> : null}
                <button
                  type="button"
                  className="mt-4 text-sm font-medium underline"
                  onClick={() => setDetailsOpen(false)}
                >
                  Lukk
                </button>
              </div>
            </div>,
            document.body,
          )
        : null}
    </span>
  );
}
