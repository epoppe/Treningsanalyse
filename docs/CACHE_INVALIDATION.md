# Cache-invalidering

## Backend

- Request-cache for coaching gjelder fortsatt innenfor én forespørsel.
- Dashboard-snapshots er varige og nøkles på dato, beregningsmodus og `data_version`.
- Plan, utviklingsanalyse og coaching publiserer med samme regel: `READY` betyr at resultatet kan leses, og et resultat lagres ikke hvis `data_version` endret seg under beregningen. Tabellene er fortsatt separate. Coaching skiller `preview` og `persist`. Plan og analyse deler `analysis_result_snapshots`, men har egne `kind`-verdier og algoritmeversjoner. Sammensetting av dagens råd ligger i `today_payload.py`, ikke i HTTP-routeren.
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

Etter synk invalideres siste aktivitet og `today` med en gang. `invalidateAfterSync` oppdaterer også helseserier, natt/døgn og datagrunnlag, fordi synk kan endre søvn, HRV, stress og Body Battery. `whatChanged(true, false)` planlegger coaching i bakgrunnen og venter ikke på full beregning før øvrige cacher oppdateres.

Etter reparasjon bruker både datakvalitetssiden og analysepanelet `invalidateAfterRepair`. Den treffer `health`, tidslinje, analyse, plan, `today` og datakvalitet. Prefikset dekker historiske perioder, ikke bare datoene som var åpne da jobben startet. Cachen tømmes ikke. Samme ferdige jobb invaliderer bare én gang, slik at statuslesing og resultatlesing ikke lager en refetch-løkke.

Analysefaner som ikke er åpne, starter ikke egne kall. Lukkede avanserte paneler henter ikke data. React Query gjenbruker gyldig cache ved gjenåpning.
