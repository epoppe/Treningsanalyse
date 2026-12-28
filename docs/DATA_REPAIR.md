# Datareparasjon

Reparasjon koordineres av `DataRepairService`. Den gjenbruker lokal Training Effect-gjenfinning, `GarminHealthSyncService`, `TrainingStressService` og eksisterende datakvalitetsrapporter.

## Flyt

1. Skann manglende, ugyldige og utdaterte verdier.
2. Gjenfinn lokale rådata.
3. Hent bare nødvendige Garmin-data innenfor budsjett.
4. Rekalkuler TSS og daglig CTL/ATL fra siste validerte kjede.
5. Oppdater datakvalitetscache.

Vanlige GET-kall mot dashboard, rekorder, utvikling og datakvalitet starter ikke reparasjon og kontakter ikke Garmin.

## Status

Datastatus og jobbstatus er adskilt. `NULL` er ikke automatisk en feil. Gyldig `0` beholdes. Løpsdynamikk på svømming er `NOT_APPLICABLE`. Eksplisitt EPOC kopieres ikke fra Garmin Training Load.

## API

- `GET /api/data-quality/repair/summary`
- `POST /api/data-quality/repair/preview`
- `POST /api/data-quality/repair/start`
- `GET /api/data-quality/repair/status/{job_id}`
- `POST /api/data-quality/repair/cancel/{job_id}`
- `POST /api/data-quality/repair/resume/{job_id}`
- `GET /api/data-quality/repair/history`
- `GET /api/data-quality/repair/results/{job_id}`

Preview er skrivebeskyttet og gjør ingen Garmin-kall. Svaret inneholder `preview_fingerprint` og det bekreftede omfanget. `POST /api/data-quality/repair/start` med samme fingeravtrykk starter jobben bare hvis grunnlaget er uendret. Endret grunnlag gir 409. Samme aktive omfang gjenbruker jobben. Et annet omfang starter ikke en ny jobb mens en reparasjon pågår.

Analysene leser `GET /api/data-quality/analysis-basis`. Lesingen er lokal, gjør ingen Garmin-kall og starter ikke reparasjon. Handlingene i analysen bruker valgt periode og de metrikkene som kan rette den oppgitte årsaken. Forhåndsvisningen fryses før start. Når jobben er ferdig, viser statusfeltet `summary` hva som ble gjenopprettet, hentet og beregnet, og hva som fortsatt mangler. Nedlasting alene regnes ikke som ferdig analyse. Ferdig reparasjon invaliderer helseserier, analyse og datagrunnlag for alle perioder, slik at en eldre reparert natt også oppdaterer historiske visninger.

Søvn og HRV regnes som til stede først når både daglig aggregat og detaljserie finnes. Reparasjonen lagrer aggregatet fra samme Garmin-svar som detaljserien, slik at søvn- og HRV-grafen kan oppdateres. Tidsserien alene er ikke nok for de grafene. Manglende FIT- eller pulsserie på aktiviteter hentes ikke av denne reparasjonen.

Etter ordinær synkronisering startes lokal reparasjon og, når synklåsen er ledig, målrettet Garmin-etterfylling med konservativt kallbudsjett. Planlagt vedlikehold kjører nattlig for 30 dager, ukentlig for 365 dager og lokal historikkontroll første søndag i måneden. Full historikk lastes ikke automatisk ned fra Garmin.

Registeret skiller `MEASURED`, `IMPORTED`, `DERIVED`, `ESTIMATED` og `USER_PROVIDED`. Statusene omfatter blant annet `AVAILABLE`, `MISSING`, `NOT_APPLICABLE`, `NOT_YET_AVAILABLE`, `SOURCE_UNAVAILABLE` og `INSUFFICIENT_INPUT`.
