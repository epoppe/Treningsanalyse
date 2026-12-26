# Ende-til-ende ytelse (7B.15)

Målingene er faktiske lokale kall mot `127.0.0.1` på samme maskin og samme treningsdatabase. Personlige helsedetaljer er ikke gjengitt.

Utgangspunkt: `9568b2bb9840584a0d9c4d520ae64af04abf5053` på `main`. Arbeidet ligger på `cursor/performance-7b15`. Ingen nyere commits fantes ved oppstart.

## Rotårsak

`measure_phase` logger millisekunder. Den rapporterte coachingverdien var `739016.11` ms, altså 739 sekunder, med `n=1` og `max_ms` lik siste måling. En senere måling var `1102100.07` ms. Klientens tidsavbrudd stoppet ikke backendarbeidet.

HTTP 500 på `GET /api/dashboard/today` kom av:

```text
sqlite3.OperationalError: no such table: recommendation_records
```

Vanlig dashboardlesing kjørte da full coaching synkront. Etter oppstart med migrering finnes `recommendation_records` og `dashboard_snapshots` (revisjon `a91c4e7b20d1`).

Rekordoversikt og utviklingsanalyse hadde egne flaskehalser. De delte ikke samme årsak som HTTP 500.

## Flyt før og etter

Før: `GET /api/dashboard/today` ventet på `training_decision_brief(detail="standard")`. Forsiden viste ett globalt lasteskjelett.

Etter: vanlig lesing returnerer snapshot eller ventende status. Coaching kjører i én bakgrunnsjobb. Forsiden viser siste aktivitet, ukeplan og datakvalitet uavhengig av anbefalingen.

## Coachingfaser

Målt under `GET /api/dashboard/today?wait=true` etter instrumentering, mens en annen coachingkjøring allerede var i gang:

| Fase | ms |
| --- | ---: |
| NextBestWorkoutService.recommend | 246163 |
| CoachingModelHealthService.assess | 20703 |
| PlanAdaptationService.assess | 3085 |
| AthleteStateService.build_state | 967 |
| ContextAdjustedTrendService.analyze_performance_bundle | 343 |
| CoachingHealthService.report | 37 |
| WeeklyPlanService.build | 78 |
| LoadVariabilityService.analyze | 2 |
| PersonalizationStabilityService.assess | 1 |
| DecisionExplanationService.build | 0 |

Samlet coachingfase: 271665 ms. Forespørselen brukte 4218 SQL-spørringer og 32 FIT-lesinger. Ordinær dashboardlesing med gyldig snapshot brukte 8 SQL-spørringer og 0 FIT-lesinger.

`wait=true` og `what-changed?wait=true` er senere endret til å vente på samme single-flight-jobb. Den endringen krever omstart av backend uten `--reload`.

## API-tider etter optimalisering

Isolert måling etter critical-speed-batch:

| Kall | Resultat |
| --- | --- |
| `/health/ready` | 68,6 ms |
| `/api/activities?limit=1&offset=0` | 59,4 ms |
| `/api/dashboard/today` varm snapshot | 32,4 ms, 8 SQL, 0 FIT |
| `/api/records/overview` kald / varm p95 | 179,0 / 31,7 ms |
| `/api/analysis/development?period=90d&multi_horizon=true` kald / varm p95 | 16869,4 / 34,0 ms |
| `/api/analysis/highlights?period=1y` kald / varm | 5897,2 / 14,6 ms |

Samtidig, varm cache: alle målte kall under 90 ms.

Samtidig mens `wait=true` kjørte coaching, serverside:

| Kall | ms |
| --- | ---: |
| `/api/dashboard/today/week` | 55,7 |
| `/api/records/overview` | 88,2 |
| `/api/analysis/development` varm | 107,9 |
| `/api/dashboard/today` | 111,5 |
| `/api/dashboard/data-quality` | 116,4 |
| `/api/activities?limit=1&offset=0` | 137,0 |

Lett aktivitetsliste under coaching holdt seg under 500 ms.

## Utviklingsanalyse

Profil før critical-speed-batch: `critical_speed` 330645 ms fordi hver av 365 dager lastet running-aktiviteter på nytt. Etter batch: serien 16,2 s, og utvalgte dager matchet daglig `calculate_critical_speed`.

Kald utviklingsanalyse er fortsatt 16,9 s. Varm prosesscache er 15–34 ms.

## First Load JS

Produksjonsbygg etter dynamisk `DevelopmentTimeline`:

| Rute | First Load JS |
| --- | --- |
| `/analyse` | 137 kB |
| `/` | 150 kB |

Utgangspunktet for Analyse var 367 kB. Målet under 220 kB er nådd.

## Nettleser

Varm lokal forside: first contentful paint 84 ms, DOMContentLoaded 58 ms. Siste aktivitet, ukeplan, datakvalitet og navigasjon var synlige. Analyse åpnet med catalog, timeseries og development. Periodesammenligning ble først hentet etter at panelet ble åpnet.

## Database

`EXPLAIN QUERY PLAN` for rekordoversikt:

- `record_definitions` bruker `ix_record_definitions_category`
- kandidater bruker `ix_record_candidates_quality_status`
- `COUNT(*)` på `record_history` med `event_type` gjør fortsatt `SCAN record_history`
- siste historikkrad bruker `ix_record_history_achieved_date`

Varm oversikt er under 300 ms. Ingen ny indeks ble lagt inn uten målt skrivekostnad.

Etter omstart: `/api/dashboard/today` 42 ms, deretter 34–35 ms. `/api/analysis/development` kald 16824 ms, varm 42–76 ms. `/api/records/overview` 199 ms første kall, deretter 21–46 ms. Lett aktivitetsliste 60–73 ms.

## Tester

Målrettede 7B.15-tester og frontend-suiten passerte. Full backend-suite etter SQLite-dispose: 1825 tester, 1 failure, 15 errors, 1 skipped. Gjenstående feil er i hovedsak lokal `.env` (`TOKEN_DIR=tokens`), Windows-fillås ved enkelte temp-databaser, manglende symlink-rettighet, og importfeil i `test_sync_job_orphans`.

## Kjente begrensninger

- Coachingberegningen tar fortsatt flere minutter. Forsiden venter ikke på den.
- Kald utviklingsanalyse er over 500 ms.
- `queue_wait_ms` er fortsatt `null`.
- `response_size_bytes` er ofte 0 fordi middleware ikke alltid ser kroppen.
- Løpsøkonomi henter fortsatt aktivitetsobjekter for valgt periode, ikke ferdige ukeaggregater.
- Analysefiltre viser fortsatt interne koder som `running`.
- CPU, minne og databaseventetid ble ikke samplet som egne p50/p95-serier i denne kjøringen.
