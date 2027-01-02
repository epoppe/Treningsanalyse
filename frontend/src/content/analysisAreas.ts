import { compatibleViewParams } from "@/content/analysisFilters";

export type AnalysisAreaId = "form" | "belastning" | "restitusjon" | "sammenhenger";

export interface AnalysisView {
  id: string;
  label: string;
  description: string;
}

export interface AnalysisArea {
  id: AnalysisAreaId;
  label: string;
  question: string;
  description: string;
  href: string;
  views: AnalysisView[];
}

export const ANALYSIS_AREAS: AnalysisArea[] = [
  {
    id: "form",
    label: "Form",
    question: "Blir jeg bedre?",
    description: "Løpsprestasjon, sammenlignbar fart og puls, løpsøkonomi, VO₂maks og rekorder.",
    href: "/analyse/form",
    views: [
      { id: "oversikt", label: "Oversikt", description: "Kort status og innganger" },
      { id: "formutvikling", label: "Formutvikling", description: "Sammenlignbar prestasjon over tid" },
      { id: "fart-puls", label: "Fart ved gitt puls", description: "Fart når pulsen holdes lik" },
      { id: "puls-fart", label: "Puls ved sammenlignbar fart", description: "Puls når farten er sammenlignbar" },
      { id: "lopsokonomi", label: "Løpsøkonomi", description: "Ukentlig løps- og økonomianalyse" },
      { id: "vo2max", label: "VO₂maks", description: "Utvikling i oksygenopptak" },
      { id: "rekorder", label: "Rekorder", description: "Personlige rekorder og prestasjonsutvikling" },
      { id: "utvikling", label: "Utvikling siste periode", description: "Formkurver for valgt periode" },
    ],
  },
  {
    id: "belastning",
    label: "Belastning",
    question: "Hvordan utvikler treningsbelastningen seg?",
    description: "Volum, intensitet, kontinuitet og historiske summer.",
    href: "/analyse/belastning",
    views: [
      { id: "oversikt", label: "Oversikt", description: "Belastning og kontinuitet" },
      { id: "training-stress", label: "Treningsbelastning", description: "Training Load og belastningsmål" },
      { id: "intensitet", label: "Intensitetsfordeling", description: "Fordeling av intensitet i perioden" },
      { id: "statistikk", label: "Historiske summer", description: "Volum og månedlige sammenligninger" },
      { id: "avansert", label: "Avansert løpeanalyse", description: "Detaljert løpsanalyse" },
      { id: "treningsstatus", label: "Treningsstatus", description: "Status for trening og form" },
      { id: "historikk", label: "Belastningshistorikk", description: "År, måned og uke" },
    ],
  },
  {
    id: "restitusjon",
    label: "Restitusjon",
    question: "Hvordan utvikler søvn og restitusjon seg?",
    description: "Søvn, HRV, hvilepuls, stress, Body Battery og dagsform.",
    href: "/analyse/restitusjon",
    views: [
      { id: "oversikt", label: "Oversikt", description: "Restitusjon over tid" },
      { id: "sovn", label: "Søvn", description: "Søvn og restitusjon" },
      { id: "natt", label: "Natt", description: "Søvnforløp, puls og HRV for én natt" },
      { id: "dogn", label: "Døgn", description: "Puls, stress, Body Battery og aktivitet for ett døgn" },
      { id: "hrv", label: "HRV", description: "Hjertefrekvensvariasjon" },
      { id: "hvilepuls", label: "Hvilepuls", description: "Hvilepuls i eksisterende visninger" },
      { id: "stress", label: "Stress", description: "Daglig stressnivå" },
      { id: "body-battery", label: "Body Battery", description: "Energi gjennom døgnet" },
      { id: "dagsform", label: "Dagsform", description: "Daglig treningsklarhet" },
      { id: "historikk", label: "Restitusjonshistorikk", description: "Prestasjon og restitusjon over måneder" },
    ],
  },
  {
    id: "sammenhenger",
    label: "Sammenhenger",
    question: "Hva samvarierer med prestasjonene mine?",
    description: "Personlig treningsrespons, miljø og observasjonelle sammenhenger. Ikke årsak.",
    href: "/analyse/sammenhenger",
    views: [
      { id: "oversikt", label: "Oversikt", description: "Kort oversikt over sammenhenger" },
      { id: "faktorer", label: "Faktorsammenligning", description: "Manuell sammenligning av faktorer" },
      { id: "treningsrespons", label: "Treningsrespons", description: "Personlige responsanalyser" },
      { id: "miljo", label: "Miljø", description: "Temperatur og terreng der det finnes" },
    ],
  },
];

export function areaById(id: string | null | undefined): AnalysisArea | undefined {
  return ANALYSIS_AREAS.find((area) => area.id === id);
}

export function parseAreaView(area: AnalysisArea, value: string | null): string {
  if (!value) return "oversikt";
  return area.views.some((view) => view.id === value) ? value : "oversikt";
}

export function viewHref(pathname: string, viewId: string, current?: URLSearchParams | string): string {
  const next = compatibleViewParams(pathname, viewId, current);
  const query = next.toString();
  return query ? `${pathname}?${query}` : pathname;
}

export function areaHref(areaId: AnalysisAreaId, view?: string, extra?: Record<string, string | null | undefined>): string {
  const params = new URLSearchParams();
  if (view && view !== "oversikt") params.set("visning", view);
  Object.entries(extra || {}).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  const query = params.toString();
  return query ? `/analyse/${areaId}?${query}` : `/analyse/${areaId}`;
}

export function resolveAnalysisArea(pathname: string): AnalysisAreaId | null {
  if (pathname === "/analyse/form" || pathname.startsWith("/analyse/form/")) return "form";
  if (pathname === "/analyse/belastning" || pathname.startsWith("/analyse/belastning/")) return "belastning";
  if (pathname === "/analyse/restitusjon" || pathname.startsWith("/analyse/restitusjon/")) return "restitusjon";
  if (pathname === "/analyse/sammenhenger" || pathname.startsWith("/analyse/sammenhenger/")) return "sammenhenger";
  return null;
}
