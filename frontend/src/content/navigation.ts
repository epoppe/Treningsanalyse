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

const ANALYSE_PATHS = [
  "/analyse",
  "/formutvikling",
  "/vo2max",
  "/ukesanalyse",
  "/rekorder",
  "/training-stress",
  "/statistikk",
  "/analytics",
  "/training-status",
  "/hrv",
  "/sovn",
  "/body-battery",
  "/stress",
  "/daglig-readiness",
  "/sammenhenger",
];

export const PRIMARY_NAV: NavItem[] = [
  { id: "today", label: "I dag", href: "/", area: "today", match: (path) => path === "/" },
  { id: "plan", label: "Plan", href: "/plan", area: "plan", match: starts("/plan") },
  {
    id: "activities",
    label: "Aktiviteter",
    href: "/aktiviteter",
    area: "activities",
    match: (path) => path.startsWith("/aktiviteter") || path.startsWith("/activities") || path.startsWith("/avspilling") || path.startsWith("/segmenter"),
  },
  {
    id: "analyse",
    label: "Analyse",
    href: "/analyse",
    area: "analyse",
    match: (path) => ANALYSE_PATHS.some((prefix) => path === prefix || path.startsWith(`${prefix}/`) || path.startsWith(`${prefix}?`)),
  },
];

export const MORE_GROUPS: NavGroup[] = [
  {
    id: "data",
    title: "Data og innstillinger",
    items: [
      { id: "data-home", label: "Data og innstillinger", href: "/data", area: "more", description: "Dekning, synk og eksisterende verktøy", match: starts("/data") },
      { id: "quality", label: "Datakvalitet", href: "/data/kvalitet", area: "more", description: "Dekning, avvik og pålitelighet", match: starts("/data/kvalitet") },
      { id: "sync", label: "Synkronisering", href: "/synkronisering", area: "more", description: "Hent og oppdater Garmin-data", match: starts("/synkronisering") },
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
