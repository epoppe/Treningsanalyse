# 7B ytelsesrapport

## Testmiljø

- Maskin: lokal Windows-maskin, samme repo som utviklingen.
- Database: `backend/data/treningsanalyse.db` med 1761 aktiviteter og 37356 rekordkandidater.
- Backend: FastAPI på `127.0.0.1:8000`, `SKIP_GARMIN_INIT=true`, `REDIS_ENABLED=false`.
- Frontend: Next.js 14.2.35 produksjonsbygg, `next start` på `127.0.0.1:3000`.
- Måling: Python/`Invoke-WebRequest` mot backend, 1 kald og 5 varme kall der annet ikke er sagt. Nettleserkontroll i innebygd nettleser.

## Baseline før konsolidering

Tidligere målt i 7B.10-leveransen, ikke gjentatt som ny fasit her:

- Cachet rekordoversikt: 25 ms p50 etter optimalisering.
- Cachet distansetabell: 43 ms p50.

## Rekordmatematikk

Syntetisk HR-cap-søk, to pulsgrenser, målt med `backend/scripts/benchmark_record_math.py`:

| Punkter | Tid | Toppminne | Avvik mot uavhengig referanse |
| --- | ---: | ---: | ---: |
| 1 000 | 0,018 s | 49 KiB | 0,0 s |
| 5 000 | 0,736 s | 636 KiB | ikke målt |
| 10 000 | 1,624 s | 1 484 KiB | ikke målt |
| 20 000 | 3,395 s | 2 699 KiB | ikke målt |
| 50 000 | 6,115 s | 8 073 KiB | ikke målt |

Referanseavvik er bare målt for 1 000 punkter, der produksjonssøket og den uavhengige referansen ga samme tid. Makspuls beregnes ikke lenger med full maske per kandidatvindu. Kandidatvinduer og antall fulle tidsseriegjennomganger ble ikke telt separat i denne kjøringen.

## API etter omstart, ledig backend

| Endepunkt | Kald | Varm p50 | Varm maks | Bytes |
| --- | ---: | ---: | ---: | ---: |
| `/api/records/overview` | 261 ms | 25 ms | 26 ms | 924 |
| `/api/records/distances?period=ALL_TIME` | 104 ms | 44 ms | 44 ms | 23216 |
| `/api/analysis/performance/overview` | 49 ms | 24 ms | 24 ms | 4955 |
| `/api/segments` | 36 ms | 25 ms | 25 ms | 139 |
| `/api/routes` | 36 ms | 34 ms | 43 ms | 13572 |
| `/api/analysis/adjustments/overview` | 491 ms | 19 ms | 19 ms | 8911 |
| `/api/analysis/adjustments/activities` temperatur, 2 ID-er | 354 ms | 1531 ms i ett oppfølgingskall | ikke p50 | 3684 |
| `/api/activities/725325623/achievements` | 439 ms | 367 ms | 449 ms | 19886 |
| `/api/activities/725325623/details` | 206 ms | 192 ms | 196 ms | 183043 |
| `/api/records/recent?limit=5` | 24 ms | 23 ms | 24 ms | 35 |
| `/api/routes/route-0188/statistics` | 353 ms | 352 ms | 373 ms | 576 |
| `/api/dashboard/today` | 130645 ms første kall etter omstart | 1028 ms og 855 ms i senere serverlogger | | |
| `/api/dashboard/comparable-sessions?activity_id=725325623` | over 90 s, avbrutt | | | |

Målene under 150 ms er nådd for varm rekordoversikt, segmentliste og formoversikt i denne målingen. Varm rutestatistikk lå rundt 352 ms og nådde ikke 150 ms. Cachet rekordoversikt under last ble målt til 76 s mens andre tunge kall pågikk, og deretter 83–120 ms da lasten falt.

Justeringsbatchen hadde ett varmt kall på 1531 ms. Det er ikke et stabilt p50.

## SQL

Målt i egen prosess med SQLAlchemy `before_cursor_execute`, ikke inne i den kjørende uvicorn-prosessen:

| Kall | SQL-setninger |
| --- | ---: |
| Rekordoversikt, kald i prosessen | 21 |
| Rekordoversikt, varm responscache | 7 |
| Prestasjoner for aktivitet 725325623 | 5 |
| Distansetabell | 10 |
| Siste rekorder | 1 |

Varm oversikt gjør fortsatt dataversjonsspørringer før cachetreff.

## Frontend

Produksjonsbygg og TypeScript-kontroll fullførte. Nettleserkontroll:

- `/rekorder` viste 9 distanserekorder og 5 km 21:57. Ved 375 px var side-overflow fraværende, og tabellen scrollet internt.
- Aktivitet 725325623 lastet prestasjoner. Rutekortet viste registrert tid fordi elapsed mangler.
- Sammenligning i observert modus ga 0 batchkall om justering. Temperatur ga ett overview-kall og ett batchkall. Retur til temperatur ga ingen nytt batchkall. Terreng brukte `adjustment_type=grade`.
- Sammenlignbare økter feilet i nettleseren etter omtrent 30 s.
- `/segmenter` viste tomt bibliotek med 0 segmenter ved 375 px uten side-overflow.
- `/formutvikling` viste utilstrekkelig grunnlag ved 375 px uten side-overflow.
- `/analyse?tab=personlig` viste `INSUFFICIENT_DATA` for temperatur, stigning og kombinert modell.
- `/avspilling/725325623` hadde ikke side-overflow ved 375, 390, 1280 eller 1440 etter layoutrettelsen. Resultattabellen scroller internt.
- Tilbakeknapp fra aktivitet til rekorder virket.
- Dashboard viste feiltilstand fordi `/api/dashboard/today` og `/api/analysis/highlights?period=1y` ble avbrutt av proxyen etter omtrent 30 s.

Ikke målt i denne kontrollen:

- Tid til første nyttige innhold og tid til interaktiv visning som egne tall.
- SQL-antall for alle sider.
- Bilderate i avspilling med fem deltakere.
- Minnebruk ved gjentatt navigasjon.
- Referansebytte under 300 ms som egen stoppeklokke.

## 7B.11B HR-cap-søk

Målingen gjelder `best_hr_caps_for_distance` med pulsgrenser 120–170 steg 5 og måldistanse 1000 m. Serien er `series_from_constant_speed(3 * (n - 1), 3, 1)`. Hver størrelse hadde 2 oppvarminger og 10 målte kjøringer. Tid er veggklokke uten `tracemalloc` inne i tidsintervallet. Toppminne er målt i et eget kall med `tracemalloc`.

Baseline er arbeidskopien før 7B.11B, målt på samme maskin med samme protokoll.

| Punkter | Baseline median | Baseline p95 | Baseline toppminne | Etter median | Etter p95 | Etter toppminne |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 5 000 | 0,2830 s | 0,2887 s | 2096 KiB | 0,0354 s | 0,0375 s | 3434 KiB |
| 10 000 | 0,5764 s | 0,5849 s | 5461 KiB | 0,0622 s | 0,0650 s | 8231 KiB |
| 20 000 | 1,1657 s | 1,1922 s | 9121 KiB | 0,1113 s | 0,1133 s | 14755 KiB |

Median for 20 000 punkter falt 90,5 %. Profilering før rettelsen viste at flaskehalsen var gjentatte `searchsorted`-oppslag per kandidatvindu. Makspuls bygde ikke lenger full boolsk maske per vindu. Den identifiserte maskeflaskehalsen fra eldre kode var derfor ikke lenger til stede. Optimaliseringen fjernet likevel unødvendige gjennomganger av tidsserien. Minnebruken økte fordi søket nå lager midlertidige vektorer.

En tidligere måling med `tracemalloc` inne i tidsintervallet ga baseline 10,30 s median for 20 000 punkter. Den protokollen ble ikke brukt som fasit, fordi minnesporingen dominerte kjøretiden.

## 7B.12 differansevalidering

Nivå B målte 5200 syntetiske sammenligninger på 71,5 s. Den raske differansetesten med 1000 aktiviteter og 4000 sammenligninger inngår i pytest og brukte 62,5 s i samme måling. Ingen av de eksakte sammenligningene overskred `1e-6`. HR-cap-søket er fortsatt en dokumentert tilnærming og bruker ikke samme toleranse som de eksakte vinduene.

## Begrensninger

- 50 000-punktsmålingen er syntetisk konstantfart, ikke en ekte FIT-serie.
- Minnetall er Python `tracemalloc`, ikke prosessens totale RSS.
- Nettleserens innebygde automasjon er ikke et gyldig bevis for 30 bilder per sekund.
- Tall under samtidig dashboard- eller sammenlignbarhetsberegning er ikke representative for ledig cachet drift.
