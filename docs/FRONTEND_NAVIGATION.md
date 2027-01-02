# Frontend-navigasjon

Autorativ modell ligger i `frontend/src/content/navigation.ts` og `frontend/src/content/analysisAreas.ts`.

## Modulgrenser

- Ruter eier URL og sammensetning.
- Visninger og paneler ligger utenfor `app/`. `AnalysisAreaPage` importerer utviklings-, sammenhengs- og historikkpanelene fra `components/analysis/AnalyseWorkspacePanels`.
- Faktorkatalogen ligger i `content/factorRelationshipMetrics.ts`.
- Serverdata hentes med React Query. Stress, Body Battery, VO2max og daglig readiness bruker samme mønster som søvn og HRV, med periode i query key og `AbortSignal` ved filterbytte.
- Vanlig GET leser lokale data. Eldre Garmin-lesestier under `/api/heart-rate`, `/api/training-status`, `/api/resting-heart-rate` og `/api/all` er beholdt, men leser lagrede rader.

## Primærområder

1. I dag — `/`
2. Plan — `/plan`
3. Aktiviteter — `/aktiviteter`, `/activities/[id]`, `/avspilling/[id]`, `/segmenter`
4. Analyse — `/analyse`

Mer på mobil og desktop gir tilgang til Data og innstillinger, ikke til sentrale trenings- eller restitusjonsanalyser.

## Analyse

`/analyse` er en spørsmålsoversikt uten tunge analysekkall.

| Område | Kanonisk URL | Spørsmål |
| --- | --- | --- |
| Form | `/analyse/form` | Blir jeg bedre? |
| Belastning | `/analyse/belastning` | Hvordan utvikler treningsbelastningen seg? |
| Restitusjon | `/analyse/restitusjon` | Hvordan utvikler søvn og restitusjon seg? |
| Sammenhenger | `/analyse/sammenhenger` | Hva samvarierer med prestasjonene mine? |

Underområder velges med `?visning=`. Ugyldig verdi faller tilbake til oversikt.

Coaching-evidens ligger på `/analyse/coaching`. Målhistorikk, rådshistorikk og anbefalingshistorikk ligger på Plan, fordi de beskriver plan og råd.

## Data og innstillinger

- `/data`
- `/data/kvalitet`
- `/synkronisering`

## Gamle lenker

Gamle ruter videresendes til kanonisk visning og beholder øvrige query-parametre og anker.

| Gammel inngang | Ny hovedinngang |
| --- | --- |
| `/formutvikling` | `/analyse/form?visning=formutvikling` |
| `/vo2max` | `/analyse/form?visning=vo2max` |
| `/ukesanalyse`, `/analyse/lopsokonomi` | `/analyse/form?visning=lopsokonomi` |
| `/rekorder` | `/analyse/form?visning=rekorder` |
| `/training-stress` | `/analyse/belastning?visning=training-stress` |
| `/statistikk` | `/analyse/belastning?visning=statistikk` |
| `/analytics` | `/analyse/belastning?visning=avansert` |
| `/training-status` | `/analyse/belastning?visning=treningsstatus` |
| `/hrv` | `/analyse/restitusjon?visning=hrv` |
| `/sovn` | `/analyse/restitusjon?visning=sovn` |
| `/body-battery` | `/analyse/restitusjon?visning=body-battery` |
| `/stress` | `/analyse/restitusjon?visning=stress` |
| `/daglig-readiness` | `/analyse/restitusjon?visning=dagsform` |
| `/sammenhenger` | `/analyse/sammenhenger?visning=faktorer` |
| `/analyse?tab=utvikling` | Form, Belastning eller Restitusjon etter valgte måltall |
| `/analyse?tab=sammenhenger` | `/analyse/sammenhenger` |
| `/analyse?tab=historikk` | `/analyse/belastning?visning=historikk` |
| `/analyse?tab=personlig` | `/analyse/form` |
| `/analyse?tab=coaching` | `/analyse/coaching` |
| `/analyse?tab=datakvalitet` | `/data/kvalitet` |

`/segmenter` og konkrete aktivitets-, segment- og sammenligningslenker er uendret.

Visningsskifte beholder kompatible filtre. `period` oversettes når målvisningen bruker et annet periodeordforråd, og filtre som `metrics` fjernes når de ikke betyr det samme. `/analyse?tab=historikk&period=90d` blir `/analyse/belastning?visning=historikk&period=90d`. Klikk på en dato i utviklingsgrafen åpner belastningshistorikken med samme uke.

Søvn, HRV, stress, Body Battery og treningsbelastning leser `period`, `from` og `to` fra URL. Oppfriskning, direkte lenke og tilbake/frem gjenskaper samme periode.

Natt og døgn ligger i Restitusjon som `?visning=natt` og `?visning=dogn`. Valgt dato ligger i `date`. Valgfrie spor ligger i `spor`, og tidssone kan settes med `sone`. Klikk på en dato i søvn- eller HRV-grafen åpner natten. Klikk på en dato i stress- eller Body Battery-grafen åpner døgnet. Gamle lenker til søvn, HRV, stress og Body Battery er uendret. Se `docs/NIGHT_DAY_VIEW.md`.

## Datalasting

Målt på produksjonsbygg (`next start`) med tom lokal database. Tallene er unike `/api`-kall etter at visningen er åpnet.

| Handling | API-kall |
| --- | --- |
| Åpne `/analyse` | Ingen analyse-API |
| Åpne Form | `/api/analysis/personal/baselines` |
| Åpne fordypningen «Fart ved gitt puls» | `/api/analysis/personal/segment-speed-at-hr?months=12` |
| Åpne Belastning | catalog, timeseries for CTL/ATL, development |
| Åpne Restitusjon | catalog, timeseries for HRV/hvilepuls, development |
| Åpne Sammenhenger | catalog, relationships, training-response for 90 dager |
| Lukk og åpne samme fordypning | Ingen nye kall |
| Gå til Belastning og tilbake til Form i samme økt | Ingen nye kall |

Til sammenligning startet den gamle Personlig-fanen 13 kall med en gang, blant annet fire 36-måneders responsanalyser, segmenthistorikk, mål og råd.

- Bare aktivt område og valgt visning monteres.
- `DeepDive` monterer innhold første gang panelet åpnes, og beholder det når panelet skjules.
- Formoversikten viser personlige normalverdier. Fart ved puls, VO₂maks, løpsøkonomi og rekorder lastes når visningen åpnes.
- Sammenhenger-oversikten viser den eksisterende sammenhengsanalysen for valgt periode. Den lange personlige treningsresponsen lastes først når fordypningen eller `visning=treningsrespons` åpnes.
- Intensitetsfordeling lastes når den visningen åpnes, med samme periode og datoavgrensning som filtrene.
- Oppgave 1 sin raske lasting på I dag, Plan og lagrede analyseresultater er uendret.

Produksjonsbygget, First Load JS:

| Rute | Før (`main`) | Etter |
| --- | --- | --- |
| `/analyse` | 140 kB | 109 kB |
| `/formutvikling` | 250 kB | 99.5 kB for videresending, 142 kB for `/analyse/form` |
| `/sovn` | 279 kB | 99.5 kB for videresending, 142 kB for `/analyse/restitusjon` |
| `/statistikk` | 261 kB | 99.5 kB for videresending, 142 kB for `/analyse/belastning` |

Selve analysevisningen lastes når området åpnes. Første lasting av området er lavere enn de gamle tunge sidene.

## Gjenbruk

Eksisterende sideinnhold er flyttet til `frontend/src/views/` og gjenbrukes av de nye analyserutene. Grafer, tabeller og analysekomponenter er de samme som før.

Delt opp eller gjenbrukt:

- `AnalyseWorkspace` leverer fortsatt `UtviklingPanel`, `SammenhengerPanel` og `HistorikkPanel`.
- `PersonalBaselines`, `SegmentSpeedAtHr`, `SegmentHrTrend`, `SegmentHrHistory`, `TrainingResponseOverview` og `EnvironmentAdjustments` monteres bare i det området de hører til.
- `GoalHistory` og `AdviceHistory` ligger på Plan, bak fordypning.
- `CoachingEvidencePanel` ligger på `/analyse/coaching`.
- `DataQualityWorkspace` og `SessionClassificationQuality` ligger på `/data/kvalitet`.

## Begrensninger

- Tom database viser manglende grunnlag. Reelle treningsøkter er ikke kontrollert i dette miljøet.
- Periodebrikker skriver `period` med `push`, så tilbake/frem kan gå til forrige periode. Egne datoer bruker `replace`.
- Noen eksisterende analysekort viser fortsatt interne gruppenavn som `LOAD · RECOVERY` ved siden av den norske forklaringen.
