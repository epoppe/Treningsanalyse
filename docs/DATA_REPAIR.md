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

Preview er skrivebeskyttet og gjør ingen Garmin-kall.

Etter ordinær synkronisering startes lokal reparasjon og, når synklåsen er ledig, målrettet Garmin-etterfylling med konservativt kallbudsjett. Planlagt vedlikehold kjører nattlig for 30 dager, ukentlig for 365 dager og lokal historikkontroll første søndag i måneden. Full historikk lastes ikke automatisk ned fra Garmin.

Registeret skiller `MEASURED`, `IMPORTED`, `DERIVED`, `ESTIMATED` og `USER_PROVIDED`. Statusene omfatter blant annet `AVAILABLE`, `MISSING`, `NOT_APPLICABLE`, `NOT_YET_AVAILABLE`, `SOURCE_UNAVAILABLE` og `INSUFFICIENT_INPUT`.
