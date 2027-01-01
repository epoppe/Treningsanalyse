const OSLO = "Europe/Oslo";

function asDate(value: string): Date | null {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** «Sist synkronisert: fredag 1. januar 2027 kl. 18:13» i Europe/Oslo. */
export function formatLastSyncLabel(iso?: string | null): string {
  if (!iso) return "Ingen synkronisering er registrert ennå.";
  const date = asDate(iso);
  if (!date) return "Ingen synkronisering er registrert ennå.";

  const weekday = new Intl.DateTimeFormat("nb-NO", { weekday: "long", timeZone: OSLO }).format(date);
  const day = new Intl.DateTimeFormat("nb-NO", { day: "numeric", timeZone: OSLO }).format(date).replace(/\.$/, "");
  const month = new Intl.DateTimeFormat("nb-NO", { month: "long", timeZone: OSLO }).format(date);
  const year = new Intl.DateTimeFormat("nb-NO", { year: "numeric", timeZone: OSLO }).format(date);
  const time = new Intl.DateTimeFormat("nb-NO", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: OSLO,
  }).format(date).replace(".", ":");

  return `Sist synkronisert: ${weekday} ${day}. ${month} ${year} kl. ${time}`;
}
