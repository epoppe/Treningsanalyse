# Ende-til-ende ytelse

Målingene er faktiske lokale kall mot `127.0.0.1` på samme maskin og samme treningsdatabase. Personlige helsedetaljer er ikke gjengitt.

## Oppgave 1 — sidevisning uten tung GET (2026-12-28)

Utgangspunkt for denne oppgaven: `f804a551d6eaeba446a5ac293a93d834d8fdaa70` på `main`. Arbeidet ligger ucommittet oppå denne HEAD. Lokale endringer i personlige baselinjer er bevart.

Miljø: Windows, `SKIP_GARMIN_INIT=true`, `REDIS_ENABLED=false`, backend uten `--reload` på `127.0.0.1:8000`, SQLite `backend/data/treningsanalyse.db` med 2289 aktiviteter og 2713 søvnrader. Frontend målt både i `next dev` og i produksjonsbygg (`next start`). Alembic-revisjon etter migrering: `c7d1e4a82b90`.

### Hva som var feil på HEAD

- `GET /api/health/sleep/range` hentet manglende dager og dager uten `overall_score` fra Garmin og skrev til databasen før svar.
- Coaching-timeout ble sjekket først etter at tråden var ferdig. En treg jobb kunne blokkere senere jobber.
- `read_or_schedule()` startet ny jobb etter `FAILED`/`TIMEOUT`. Polling hvert andre sekund kunne dermed lage en retry-løkke.
- `/api/analysis/development` og `/api/analysis/highlights` var raske bare med varm prosesscache. Omstart ga full rekalkulering.
- `/api/dashboard/plan` bygde mesosyklus og plantilpasning i GET-kallet.
- Dataversjonen brukte siste datoer og `SyncJob.updated_at`. Rettelser av eldre målinger kunne overses, mens jobbprogresjon kunne invalidere analyser.
- `NextBestWorkoutService.recommend` lastet og klassifiserte samme aktiviteter flere ganger. Dagens varighetskurve ble bygget på nytt selv når lagret snapshot var ferskt.

### Før-målinger på denne HEAD, samme database

Målt før kodeendringene, backend allerede i gang:

| Kall | Resultat |
| --- | --- |
| `/health/live` | 62,9 ms |
| `/api/dashboard/today` første / under coaching | 516 ms / 1498 ms |
| `/api/dashboard/plan` | tidsavbrudd ved 90 s |
| `/api/health/sleep/range` 7 dager | 1045,8 ms, Garmin-henting og skriving for 2026-12-27 og 2026-12-28 |
| `/api/health/sleep/range` 90 dager | 277,4 ms |
| `/api/analysis/development?period=90d` kald / varm | 36105,3 / 229,6 ms |
| `/api/analysis/highlights?period=1y` kald / varm | 27194,4 / 91,4 ms |
| `/api/activities?limit=1&offset=0` | 61,4 ms |

Søvn-GET skrev to dager under førmålingen. Databasen ble ikke slettet eller rekonstruert.

### Etter-målinger etter omstart med lagrede resultater

Første lesing etter backend-omstart, lagret snapshot funnet:

| Kall | ms | Status |
| --- | ---: | --- |
| `/api/dashboard/today` | 104,2 | READY hit |
| `/api/dashboard/today/status` | 58,9 | READY hit |
| `/api/dashboard/plan` | 63,5 | READY hit |
| `/api/health/sleep/range` 7 dager | 9,3 | 7 lagrede dager |
| `/api/health/sleep/range` 90 dager | 15,0 | 90 lagrede dager |
| `/api/analysis/development?period=90d&multi_horizon=true&wait=false` | 51,2 | READY, 7 domener |
| `/api/analysis/highlights?period=1y&wait=false` | 50,4 | READY hit |
| `/api/activities?limit=1&offset=0` | 17,5 | |
| Manglende `/api/analysis/development?period=28d&multi_horizon=true&wait=false` | 54,9 | QUEUED miss |

Varm lesing, 20 repetisjoner, p95:

| Kall | p50 ms | p95 ms | n |
| --- | ---: | ---: | ---: |
| søvn 7 dager | 12,6 | 30,4 | 20 |
| søvn 90 dager | 15,1 | 34,5 | 20 |
| today | 58,3 | 74,3 | 20 |
| today/status | 59,3 | 78,8 | 20 |
| plan | 53,8 | 65,8 | 20 |
| development 90d | 47,8 | 60,3 | 20 |
| highlights 1y | 50,9 | 62,6 | 20 |
| activities limit=1 | 9,6 | 18,0 | 20 |

Etter at en historisk coachingberegning var ferdig, ny varm serie n=20: søvn p95 27,2 ms, today 55,3 ms, plan 51,3 ms, development 57,4 ms, activities 20,0 ms.

`collect_versions`: p50 7,8 ms, p95 8,2 ms, n=20. Søvnradtelling før og etter søvnlesing: 2713 = 2713. Ingen Garmin-kall i backendloggen ved vanlig søvnlesing.

Mens 28d-utviklingsjobben kjørte, n=20: activities p95 29,8 ms, sleep 31,4 ms, today 55,0 ms, plan 72,8 ms. Jobben publiserte READY med 7 domener.

`POST /api/dashboard/today/retry` returnerte READY på 81,7 ms fordi gyldig snapshot for samme dataversjon allerede fantes. Retry startet derfor ikke en ny coachingkjøring.

### Produksjonsbygg, første nyttige innhold

Målt i nettleser mot `next start` og lokal backend med lagrede data:

| Side | FCP | Første API | Nyttig innhold |
| --- | ---: | --- | --- |
| I dag | 180 ms | activities 128 ms, today 190 ms | siste aktivitet, ukeplanstripe og datakvalitet synlige |
| Plan | 44 ms | `/api/dashboard/plan` 66 ms | lagret ukeplan og plan mot faktisk |
| Søvn | 64 ms | sleep/range 25 ms | 91 målinger og dekningsmelding |
| Analyse | 48 ms | development 7 ms | 7 domenekort fra lagret resultat |

Målet om første nyttige innhold under 1 sekund er nådd i dette produksjonsbygget med lokale data.

### Coachingprofil

Før batching på dagens dato: `recommend` 92362 ms, 633 SQL, 29 FIT.

Etter aktivitetsbatch og gjenbruk av fersk `duration_curve` for dagens as-of: `recommend` 25735 ms, 637 SQL, 28 FIT. Critical power falt fra omtrent 62,5 s til 111,8 ms når snapshot kunne gjenbrukes. Gjenværende flaskehals den gangen var kalibrering/kontekst, omtrent 20 s.

På tidspunktet for oppgave 1 beregnet historisk `GET /api/dashboard/today?target_date=2026-12-27` fortsatt synkront. Den kjøringen tok 119381 ms, 5439 SQL og 65 FIT. `NextBestWorkoutService.recommend` tok 85004 ms fordi historisk as-of ikke gjenbrukte dagens lagrede varighetskurve. Mens den synkrone kjøringen pågikk, var activities p95 804 ms over 20 kall. Oppfølgingen under flytter historisk GET til samme bakgrunnskø.

### Migrering

Ny tabell `analysis_result_snapshots` via `c7d1e4a82b90`, revisjon fra `b4e7c19a62d0`. Eksisterende aktiviteter, søvn, planer og dashboardsnapshots er uendret. Backup ble skrevet før migrering. Søvnradtelling forble 2713.

### Tester i denne kjøringen

- `tests.test_page_read_performance`, `tests.test_dashboard_fast_path`, `tests.test_plan_dashboard_api`, `tests.test_analysis_workspace_api`: 42 tester, OK.
- Frontend: 78 suiter, 432 tester, OK.
- `npm run lint`: bare den eksisterende advarselen i `DevelopmentTimeline.tsx`.
- `npm run build`: OK.

`backend/tests/test_page_read_performance.py` og `frontend/src/hooks/useTodayDashboard.test.ts` er unntatt fra `.gitignore` og inngår i den inncommittede suiten.

### Kjente begrensninger etter oppgave 1

- Kald coaching og kald utviklingsanalyse er fortsatt godt over 500 ms. Vanlig GET venter ikke på dem når lagret resultat mangler; da returneres ventende status.
- Historisk `/api/dashboard/today?target_date=` og ukeoppslaget er rettet i oppfølgingen under. Teksten over beskriver tilstanden rett etter oppgave 1.
- Retry av coaching med gyldig snapshot for samme dataversjon starter ikke ny beregning.
- Analysepolling laster fortsatt hele development-payloaden. Statusendepunktet starter ingen jobb.
- `queue_wait_ms` logges fortsatt ofte som `null` i HTTP-middleware.
- Produksjonsmålingen brukte `next start`. Next advarte om `output: standalone`.

### Lokal måling

```powershell
$env:SKIP_GARMIN_INIT='true'
$env:REDIS_ENABLED='false'
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Deretter, i en annen terminal:

```powershell
1..20 | ForEach-Object { curl.exe -s -o NUL -w "%{time_total}`n" "http://127.0.0.1:8000/api/health/sleep/range?start_date=2026-12-21&end_date=2026-12-28" }
1..20 | ForEach-Object { curl.exe -s -o NUL -w "%{time_total}`n" "http://127.0.0.1:8000/api/dashboard/today" }
1..20 | ForEach-Object { curl.exe -s -o NUL -w "%{time_total}`n" "http://127.0.0.1:8000/api/dashboard/plan" }
1..20 | ForEach-Object { curl.exe -s -o NUL -w "%{time_total}`n" "http://127.0.0.1:8000/api/analysis/development?period=90d&multi_horizon=true&wait=false" }
curl.exe -s "http://127.0.0.1:8000/api/analysis/development?period=28d&multi_horizon=true&wait=false"
```

Skill første svar med `QUEUED`/`REFRESHING` fra senere `READY`. Ikke start full historisk Garmin-synk for målingen.

### Manuell sjekkliste

- I dag: siste aktivitet, anbefaling og datakvalitet vises. Statuspolling stopper når anbefalingen er READY/FAILED/TIMEOUT.
- Plan: lagret ukeplan vises uten å vente på mesosyklus. Siden åpner ingen ny plan.
- Søvn: lagrede netter vises selv om perioden har hull. Ingen Garmin-kall. Lenke til synkronisering.
- Analyse: lagrede domenekort vises etter omstart. Manglende periode gir ventende status, deretter publisert resultat.

---

## 7B.15 — eldre målinger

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

## Oppfølging etter oppgave 1 og 2

Utgangspunkt: `bfc17ce8cb331ceac19845e53f5a9620522f7f05`. Rettelsene er committet som `f71af03f152b5077f124394d768a86ef7fa734bf`.

Rettelser:

- `READY` krever lagret resultat. Lagringsfeil blir eksplisitt feil. Oppryddingsfeil etter vellykket commit endrer ikke publiseringen.
- Coaching-, analyse- og planjobber venter i kø. `COACHING_MAX_RUNNING=1` og `COACHING_MAX_PENDING=8` er separate grenser. Tester teller faktiske prosesser med spawn.
- I dag og Plan bruker `TrainingPlanStore.get_plan_for_date()`. En plan gjelder fra sin `week_start` til søndag i samme kalenderuke.
- Gamle analysefaner bygger URL med `URLSearchParams`. Periode i URL styrer søvn, HRV, stress, Body Battery og treningsbelastning.
- Dataversjonen tar med stress, Body Battery, aktivitetspuls, klassifisering og algoritme-/modellversjon.
- I dag viser forrige anbefaling ved `FAILED`/`TIMEOUT`, merket som tidligere resultat.
- Historisk `GET /api/dashboard/today?target_date=` bruker samme bakgrunnskø.

### Faktisk måling på denne VM-en

Linux, `SKIP_GARMIN_INIT=true`, backend med `--reload`. SQLite hadde ingen aktiviteter og ingen søvnrader. Dette er ikke Windows-databasen med 2289 aktiviteter fra oppgave 1.

Etter at today, historisk today, plan, development og highlights var forespurt, n=20:

| Kall | p50 | p95 | Resultat |
| --- | ---: | ---: | --- |
| `/api/dashboard/today` | 7,0 ms | 7,5 ms | `READY`, `as_of=2026-12-28` |
| `/api/dashboard/today?target_date=2026-12-27` | 7,0 ms | 7,3 ms | først `QUEUED`, deretter `READY`, `as_of=2026-12-27` |
| `/api/dashboard/plan` | 7,1 ms | 7,5 ms | `STALE`, deretter lagret planstatus |
| `/api/analysis/development?period=90d&multi_horizon=true&wait=false` | 7,3 ms | 7,7 ms | lagret eller ventende analyse |
| `/api/activities?limit=20` | 3,6 ms | 6,8 ms | tom liste |
| `/api/health/sleep/range` | 3,3 ms | 4,2 ms | tom liste |

Historisk GET returnerte under 20 ms mens jobben sto i kø. Den ventet ikke 119 sekunder i forespørselen.

### Tester i oppfølgingen

- Backend: `test_followup_publish_queue`, `test_page_read_performance`, `test_dashboard_fast_path`, `test_plan_dashboard_api`, `test_dashboard_snapshot`, `test_analysis_workspace_api`, `test_coaching_singleflight`, `test_coaching_hardening`.
- Frontend: 83 suiter, 452 tester, OK.
- `npm run lint`: bare den eksisterende advarselen i `DevelopmentTimeline.tsx`.
- `npx tsc --noEmit` og `npm run build`: OK.
- `npm run test:guardrails`: 51 OK, 1 kjent feil i `test_no_asyncio_run_in_domain` som også feiler på utgangspunktet.

## Oppgave 5 — lokal lesing og datatilgang (2026-12-28)

Målt på samme VM og samme tomme SQLite-database, backend med `--reload`, `SKIP_GARMIN_INIT=true`. Tallene er syntetiske i den forstand at databasen ikke har brukerens treningshistorikk. Ingen Garmin-synk ble kjørt.

Før endringen, n=8:

| Kall | Status | p95 |
| --- | ---: | ---: |
| `/api/health/sleep/range` | 200 | 5,3 ms |
| `/api/health/hrv/range` | 200 | 4,6 ms |
| `/api/health/body-battery/range` | 200 | 1,2 ms |
| `/api/analysis/body-battery` | 200 | 4,0 ms |
| `/api/training-status` | 500 | 3,0 ms |
| `/api/heart-rate` | 500 | 2,8 ms |
| `/api/all` | 500 | 5,9 ms |
| `/api/health/sleep/{dato}` | 500 | 1,3 ms |

Body Battery-range svarte raskt fordi Garmin-klienten ikke var innlogget og returnerte tom liste. Det var likevel et live-kall, ikke en lokal lesing.

Etter endringen, samme miljø, n=8:

| Kall | Status | p95 |
| --- | ---: | ---: |
| `/api/health/sleep/range` | 200 | 5,2 ms |
| `/api/health/hrv/range` | 200 | 5,5 ms |
| `/api/health/body-battery/range` | 200 | 5,2 ms |
| `/api/analysis/body-battery` | 200 | 4,4 ms |
| `/api/training-status` | 200 | 5,8 ms |
| `/api/heart-rate` | 200 | 7,1 ms |
| `/api/all` | 200 | 6,2 ms |
| `/api/health/sleep/{dato}` uten rad | 404 | 4,4 ms |

Produksjonsbygget beholdt lazy lasting: `/analyse/form`, `/analyse/belastning`, `/analyse/restitusjon` og `/analyse/sammenhenger` hadde First Load JS 151 kB. Felles First Load JS var 89,5 kB.

### Gjenstående begrensninger

- Kald coaching kan fortsatt ta lang tid. Vanlig GET venter ikke på den.
- Denne VM-en har tom aktivitets- og søvnhistorikk. Planregelen med lagret plan er dekket av tester, ikke av en lagret ukeplan i den lokale nettleserkjøringen.
- `wait=true` venter fortsatt på bakgrunnsjobben, med kø og timeout.
- Full historikkskanning unngås ved aggregater (`count`/`max`/`sum`), ikke ved en egen revisjonstabell.
