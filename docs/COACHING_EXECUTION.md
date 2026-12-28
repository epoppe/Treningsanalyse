# Coaching-kjøring

## Før

`GET /api/dashboard/today` kalte `CoachingOrchestrator.training_decision_brief(..., detail="standard")` synkront. Vanlig lesing av forsiden startet derfor full coaching, trendanalyse og forklaring.

Etter synk kalte frontend `what-changed?refresh=true`, som kjørte `generate_live_decision()`. Deretter ble `today`-cachen invalidert, og en ny dashboardforespørsel kunne starte samme tunge beregning på nytt.

Request-cachen i `coaching_request_cache.py` gjaldt bare én forespørsel.

## Etter

1. Vanlig `GET /api/dashboard/today` leser et versjonert snapshot.
2. Mangler gyldig snapshot, returneres `REFRESHING`, `STALE` eller `FAILED` uten å vente på full beregning.
3. Én bakgrunnsjobb per `dato|modus|data_version` kjører i en egen prosess med egen databasesesjon.
4. Samtidige like forespørsler deler samme jobb. Ventende jobber starter ikke prosess før det er ledig kapasitet.
5. Etter synk planlegges én persist-jobb. Vanlig dashboardlesing gjenbruker persist-snapshot når dataversjonen matcher.
6. Historisk `target_date` bruker samme snapshot-, kø- og timeoutflyt. Vanlig GET returnerer lagret resultat eller ventende status. Beregningen bruker den valgte datoen som as-of.
7. `wait=true` og `persist=true` venter på samme jobb som bakgrunnsberegningen. De beregner ikke utenfor køen.

Vanlig GET skriver ikke nye ledger-poster. Persist skjer i bakgrunnsjobben etter synk. `what-changed?wait=true` starter ikke lenger en egen `generate_live_decision()` i tillegg til snapshot-jobben.

## Jobbregler

- `COACHING_MAX_RUNNING` er standard 1. `COACHING_MAX_PENDING` er standard 8.
- Samme nøkkel starter ikke en ny jobb mens forrige er `PENDING`, `RUNNING` eller `RETRYING`.
- Ny dataversjon erstatter foreldet ventende eller retryende jobb i samme familie.
- Hvis dataversjonen endres under beregning, publiseres ikke det gamle resultatet.
- `READY` betyr at resultatet er lagret og kan leses. Lagringsfeil blir `FAILED`, ikke `READY`.
- `COMPLETE` uten lagret resultat gir `FAILED` med `RESULT_NOT_PUBLISHED`, ikke evig `REFRESHING`.
- Jobben har egen `SessionLocal` og lukker sesjonen etterpå.
- En bakgrunnsjobb holder ikke en skrivetransaksjon åpen under selve analysen; snapshot skrives etter at payload er ferdig.
- Backend-stopp kaller `RUNNER.shutdown()` og avslutter kjørende prosesser.

## Status

- `READY`: lagret resultat for gjeldende dataversjon som leseren kan hente.
- `STALE`: eldre ferdig resultat mens ny beregning pågår.
- `REFRESHING`: ingen ferdig anbefaling ennå.
- `FAILED`: siste jobb feilet. Feilen skjules ikke med en standardøkt.
