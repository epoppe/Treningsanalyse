export type NavArea = "today" | "plan" | "activities" | "analyse" | "more";

export interface NavItem {
  id: string;
  label: string;
  href: string;
  area: NavArea;
  description?: string;
  match: (path: string) => boolean;
}

export interface NavGroup {
  id: string;
  title: string;
  items: NavItem[];
}

const starts = (prefix: string) => (path: string) => path === prefix || path.startsWith(`${prefix}/`);

export const PRIMARY_NAV: NavItem[] = [
  { id: "today", label: "I dag", href: "/", area: "today", match: (path) => path === "/" },
  { id: "plan", label: "Plan", href: "/plan", area: "plan", match: starts("/plan") },
  {
    id: "activities",
    label: "Aktiviteter",
    href: "/aktiviteter",
    area: "activities",
    match: (path) => path.startsWith("/aktiviteter") || path.startsWith("/activities") || path.startsWith("/avspilling"),
  },
  { id: "analyse", label: "Analyse", href: "/analyse", area: "analyse", match: starts("/analyse") },
];

export const MORE_GROUPS: NavGroup[] = [
  {
    id: "performance",
    title: "Trening og prestasjon",
    items: [
      { id: "form", label: "Formutvikling", href: "/formutvikling", area: "more", description: "Sammenlignbar prestasjon over tid", match: starts("/formutvikling") },
      { id: "records", label: "Mine rekorder", href: "/rekorder", area: "more", description: "Personlige rekorder og milepæler", match: starts("/rekorder") },
      { id: "segments", label: "Mine segmenter", href: "/segmenter", area: "more", description: "Gjengående delstrekninger", match: starts("/segmenter") },
      { id: "economy", label: "Løpsøkonomi", href: "/analyse/lopsokonomi", area: "more", description: "Ukentlig løps- og økonomianalyse", match: (path) => path.startsWith("/analyse/lopsokonomi") || path.startsWith("/ukesanalyse") },
      { id: "vo2", label: "VO₂maks", href: "/vo2max", area: "more", description: "Utvikling i oksygenopptak", match: starts("/vo2max") },
      { id: "load", label: "Treningsbelastning", href: "/training-stress", area: "more", description: "Training Load og belastning", match: starts("/training-stress") },
    ],
  },
  {
    id: "health",
    title: "Helse og restitusjon",
    items: [
      { id: "hrv", label: "HRV", href: "/hrv", area: "more", description: "Hjertefrekvensvariasjon", match: starts("/hrv") },
      { id: "sleep", label: "Søvn", href: "/sovn", area: "more", description: "Søvn og restitusjon", match: starts("/sovn") },
      { id: "body-battery", label: "Body Battery", href: "/body-battery", area: "more", description: "Energi gjennom døgnet", match: starts("/body-battery") },
      { id: "stress", label: "Stress", href: "/stress", area: "more", description: "Daglig stressnivå", match: starts("/stress") },
      { id: "readiness", label: "Dagsform", href: "/daglig-readiness", area: "more", description: "Daglig treningsklarhet", match: starts("/daglig-readiness") },
      { id: "training-status", label: "Treningsstatus", href: "/training-status", area: "more", description: "Status for trening og form", match: starts("/training-status") },
    ],
  },
  {
    id: "data",
    title: "Data og verktøy",
    items: [
      { id: "quality", label: "Datakvalitet (snarvei)", href: "/analyse?tab=datakvalitet", area: "analyse", description: "Snarvei til Analyse · dekning og avvik", match: () => false },
      { id: "sync", label: "Synkronisering", href: "/synkronisering", area: "more", description: "Hent og oppdater Garmin-data", match: starts("/synkronisering") },
      { id: "stats", label: "Statistikk", href: "/statistikk", area: "more", description: "Volum og historiske summer", match: starts("/statistikk") },
      { id: "analytics", label: "Avanserte analyser", href: "/analytics", area: "more", description: "Detaljert løpeanalyse", match: starts("/analytics") },
      { id: "relations", label: "Sammenhenger", href: "/sammenhenger", area: "more", description: "Manuelle sammenligninger", match: starts("/sammenhenger") },
    ],
  },
];

export const MORE_NAV = MORE_GROUPS.flatMap((group) => group.items);

export function pathOnly(pathname: string): string {
  return pathname.split("?")[0] || "/";
}

export function resolveNavArea(pathname: string): NavArea {
  const path = pathOnly(pathname);
  const primary = PRIMARY_NAV.find((item) => item.match(path));
  if (primary) return primary.area;
  if (MORE_NAV.some((item) => item.match(path))) return "more";
  return "today";
}

export function isMoreItemActive(pathname: string, href: string): boolean {
  const path = pathOnly(pathname);
  if (href.includes("?")) return false;
  return path === href || path.startsWith(`${href}/`);
}
