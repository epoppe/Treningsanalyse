# Inkrementell beregning

Dataversjonen bygges av aktivitetsantall og siste starttid, siste søvn-/HRV-/hvilepulsdato, siste synkjobb, aktiv plan, modellversjon og algoritmeversjon. Dagens dato alene brukes ikke som cache-nøkkel.

## Avhengigheter

| Endring | Oppdateres | Oppdateres ikke automatisk |
| --- | --- | --- |
| Ny aktivitet | aktivitetsversjon, dashboard-snapshot, siste aktivitet, belastningsserie, rekorder/segmenter etter eksisterende jobber | søvn og HRV |
| Historisk aktivitet | senere rullerende CTL/ATL/TSB og berørte trender | nattlige helsemål |
| Ny søvn eller HRV | helseversjon og coaching-snapshot | GPS-segmenter og rekordgeometri |
| Endret plan | planversjon og dashboard-snapshot | FIT-tidsserier |
| Ny algoritme-/modellversjon | `data_version` og coaching-snapshot | rå Garmin-observasjoner |

Trendanalysen henter lengste vindu én gang og skjærer kortere vinduer fra samme serie når reglene tillater det. CTL/ATL primes én gang. HRV-, EF-, consistency- og durability-serier hentes i batch, med samme regler som før.

Critical speed-serien lastet tidligere running-aktiviteter og FIT-efforts på nytt for hver kalenderdag. Nå lastes running-aktiviteter og FIT-detaljer én gang, efforts trekkes ut én gang, og hver dag filtreres med samme lookback og tilpasning som den daglige beregningen.

Full historisk rekalkulering kjøres ikke ved vanlig dashboardlesing.

Datareparasjon i 7B.16 bruker samme regler: lokal gjenfinning først, deretter målrettet Garmin-etterfylling, og rekalkulering bare av berørte TSS- og lastverdier. Se `docs/DATA_REPAIR.md`.

