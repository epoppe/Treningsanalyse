"use client";

import { useId, useState } from "react";

export function DeepDive({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  const [mounted, setMounted] = useState(false);
  const [open, setOpen] = useState(false);
  const panelId = useId();

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-3">
      <button
        type="button"
        className="text-left text-sm font-medium text-slate-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => {
          setMounted(true);
          setOpen((current) => !current);
        }}
      >
        {open ? `Skjul ${title}` : `Åpne ${title}`}
      </button>
      <div id={panelId} className="mt-3" hidden={!open}>
        {mounted ? children : null}
      </div>
    </section>
  );
}
