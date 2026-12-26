# Coaching-kjøring

## Før

`GET /api/dashboard/today` kalte `CoachingOrchestrator.training_decision_brief(..., detail="standard")` synkront. Vanlig lesing av forsiden startet derfor full coaching, trendanalyse og forklaring.

Etter synk kalte frontend `what-changed?refresh=true`, som kjørte `generate_live_decision()`. Deretter ble `today`-cachen invalidert, og en ny dashboardforespørsel kunne starte samme tunge beregning på nytt.

Request-cachen i `coaching_request_cache.py` gjaldt bare én forespørsel.

## Etter

1. Vanlig `GET /api/dashboard/today` leser et versjonert snapshot.
2. Mangler gyldig snapshot, returneres `REFRESHING`, `STALE` eller `FAILED` uten å vente på full beregning.
3. Én bakgrunnsjobb per `dato|modus|data_version` kjører i en egen tråd med egen databasesesjon.
4. Samtidige like forespørsler deler samme jobb.
5. Etter synk planlegges én persist-jobb. Vanlig dashboardlesing gjenbruker persist-snapshot når dataversjonen matcher.
6. Historisk dato beregner fortsatt ferdig i forespørselen, slik at historisk semantikk bevares.
7. `wait=true` og `persist=true` for dagens dato venter på samme single-flight-jobb som bakgrunnsberegningen.

Vanlig GET skriver ikke nye ledger-poster. Persist skjer i bakgrunnsjobben etter synk. `what-changed?wait=true` starter ikke lenger en egen `generate_live_decision()` i tillegg til snapshot-jobben.

## Jobbregler

- Maks én samtidig coaching-arbeider.
- Samme nøkkel starter ikke en ny jobb mens forrige er `PENDING` eller `RUNNING`.
- Hvis dataversjonen endres under beregning, publiseres ikke det gamle resultatet som gjeldende.
- Jobben har egen `SessionLocal` og lukker sesjonen etterpå.
- En bakgrunnsjobb holder ikke en skrivetransaksjon åpen under selve analysen; snapshot skrives etter at payload er ferdig.

## Status

- `READY`: gyldig snapshot for gjeldende dataversjon.
- `STALE`: eldre ferdig resultat mens ny beregning pågår.
- `REFRESHING`: ingen ferdig anbefaling ennå.
- `FAILED`: siste jobb feilet. Feilen skjules ikke med en standardøkt.
