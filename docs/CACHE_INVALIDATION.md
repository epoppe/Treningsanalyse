# Cache-invalidering

## Backend

- Request-cache for coaching gjelder fortsatt innenfor én forespørsel.
- Dashboard-snapshots er varige og nøkles på dato, beregningsmodus og `data_version`.
- Trendresultater caches i prosessen per analysedato, vinduer, metrikkutvalg og `data_version`.
- Rekordoversikt beholder den eksisterende korte responscachen, nå med databasetelling.

## Frontend

Felles nøkler:

- `activityKeys.all`
- `activityKeys.latest`
- `todayKeys.all`
- `todayKeys.dashboard`
- `todayKeys.week`
- `todayKeys.quality`

Etter synk invalideres siste aktivitet og `today` med en gang. `whatChanged(true, false)` planlegger coaching i bakgrunnen og venter ikke på full beregning før øvrige cacher oppdateres.

Analysefaner som ikke er åpne, starter ikke egne kall. Lukkede avanserte paneler henter ikke data. React Query gjenbruker gyldig cache ved gjenåpning.
