# Datakvalitet for treningshistorikk

Datakvalitetsmodulen er lokal og skrivebeskyttet mot originale treningsdata. Ordinær analyse starter ingen Garmin-kall, ingen migrering og ingen etterfylling.

## Gjenbruk

Rapporten bygger på eksisterende tjenester:

- `build_garmin_coverage_report` for Garmin-helsedekning, Training Effect, Training Load og EPOC
- `build_training_effect_coverage` for skillet mellom aerob Training Effect, anaerob Training Effect, eksplisitt EPOC, legacy EPOC og Garmin Training Load
- `KNOWN_API_FLOORS` for historisk kildestøtte for HRV, Body Battery, stress og søvn
- `hr_integration` for observert, interpolert og effektiv pulsdekning
- `assess_temperature` og `weather_diagnostics` for temperaturkilder
- `effective_quality_status` for manuelle rekordbeslutninger
- `route_quality_service` og `segment_quality_service` for geografisk anvendelighet

Garmin-dekningsrapporten er ikke erstattet. Datakvalitetssiden viser den sammen med de nye dimensjonene.

## Felles modell

Hver vurdering har teller, nevner, dekning, gyldighet, status, årsakskoder og algoritmeversjon `data-quality-v1`.

Dekning og gyldighet reduseres ikke til ett samlet kvalitetstall.

## Analysenes datagrunnlag

`GET /api/data-quality/analysis-basis` skiller kildedekning, beregningsstatus og faglig evidens. Statusnavnene mapper eldre verdier slik:

| Kontrakt | Eldre navn med samme betydning |
| --- | --- |
| `available` | `AVAILABLE`, `DATA_AVAILABLE` |
| `partial` | `PARTIAL`, `PARTIAL_DATA` |
| `not_synced` | `MISSING`, `MISSING_EXPECTED` |
| `reported_empty` | `NO_DATA`, `garmin_reported_none`, `reported_empty` |
| `unknown` | `NOT_VERIFIED`, `UNKNOWN_AVAILABILITY` |
| `not_supported` | `UNSUPPORTED`, `not_stored` |
| `calculation_missing` | lagret kilde uten beregning |
| `outdated` | `OUTDATED` |
| `in_progress` | aktiv reparasjonsjobb |
| `failed` | `AUTH_REQUIRED`, `RATE_LIMITED`, `FAILED` |
| `rejected_quality` | `INVALID`, `rejected_quality` |
| `insufficient_sample` | `INSUFFICIENT_DATA`, `INSUFFICIENT_INPUT` |

Tom serie betyr ikke at klokken mangler støtte. Autentiseringsfeil og rate limit er `failed`, ikke `reported_empty`. Gyldig `0` telles som måling. Valgfritt spor blokkerer ikke analysen. Ufullført inneværende natt telles ikke som manglende før det finnes lagret verdi eller bekreftet tom kilde.

Nevnere:

- Søvn og HRV: netter datert etter oppvåkning.
- Natt og døgn: valgt dato. Punktantall er ikke tidsdekning.
- Form: løpeøkter i både gjeldende periode og referanseperiode. Sammenlignbare økter krever puls, fart og stabile segmenter. Terskelen er 20, samme som puls ved fast hastighet.
- Belastning: aktiviteter. TSS og Garmin Training Load holdes adskilt.
- I dag og Plan: siste sju dager, og bare mangler som kan påvirke anbefaling eller plan.

Eksisterende reparasjon henter ikke manglende FIT- eller pulsserier. Formanalysen tilbyr derfor ikke «Hent manglende data» for de hullene. For få sammenlignbare økter gir forklaring, ikke ny synk.

Tilgjengelighetskategorier:

- `AVAILABLE_VALID`
- `AVAILABLE_PARTIAL`
- `AVAILABLE_INVALID`
- `MISSING_EXPECTED`
- `NOT_SUPPORTED`
- `NOT_APPLICABLE`
- `UNKNOWN_AVAILABILITY`
- `SOURCE_NOT_EXPOSED`

## Nevnere

```
eligible_count = observasjoner der måltallet forventes
coverage_pct = available_count / eligible_count * 100
validity_pct = valid_count / available_count * 100
```

Ved null nevner returneres `null`. GPS forventes ikke for tredemølle. Løpsdynamikk forventes for løping, ikke for svømming eller styrke. HRV forventes ikke før dokumentert eller først observert kildestøtte.

Eksplisitt EPOC som aldri er lagret vises som kildebegrensning. Verdien 0 for Training Effect er en måling.

## Ytelse

Lett oversikt og historisk matrise bruker databaseaggregater og cache med fingeravtrykk. Full FIT-gjennomgang kjøres bare ved detaljvisning eller `validate_training_history.py --full`. Dashboardet kaller ikke datakvalitetsanalysen.

Målt 25. desember 2026 mot lokal SQLite med 1761 aktiviteter, Windows, Python 3.12:

| Kall | Kald | Cachet p95 |
| --- | --- | --- |
| Oversikt | 3,8 s | 36 ms |
| Historisk matrise | 1,5 s | 37 ms |
| Avviksliste | cachet etter oversikt | 33 ms |
| Én aktivitets serieanalyse | 57 ms | – |

Cachet visning ligger under målene 200/300/250 ms. Første lasting er tregere enn målene og bør fortsatt forbedres med mer SQL-aggregering. Full seriegjennomgang av 1761 aktiviteter tok 58 s. HTTP-målingen inkluderer lokal klientoverføring.

`GET /api/data-quality/analysis-basis` er en egen lett lesing. Målt 28. desember 2026 på denne Linux-maskinen, uten å skrive til `backend/data/treningsanalyse.db`:

| Miljø | Datamengde | Verste p95 |
| --- | --- | --- |
| Direkte lesing, midlertidig SQLite, 40 kall | 400 dager, 376 søvn, 376 HRV, 134 aktiviteter, 222 tidsserier, 400 belastningsdager | 4,8 ms i ro |
| Samme base mens lokal reparasjon var `processing` | Samme | 18,9 ms |
| HTTP mot utviklingsdatabasen, 30 kall | 7 netter med tidsserie, 0 søvnaggregat, 0 HRV-aggregat, 0 aktiviteter | 15,2 ms |

Alle målingene lå under 500 ms. Lesingen gjorde ingen Garmin-kall.

## Personvern

Ordinære logger skal ikke inneholde tokens, komplette GPS-spor eller rå helseserier. Personlige valideringsrapporter lagres lokalt og skal ikke inn i Git.

## Kommandoer

```bash
cd backend
PYTHONPATH=. .venv/Scripts/python.exe scripts/validate_training_history.py --summary
PYTHONPATH=. .venv/Scripts/python.exe scripts/validate_training_history.py --year 2024 --activity-type running
PYTHONPATH=. .venv/Scripts/python.exe scripts/validate_personal_records.py --report-only
```

Historisk rekordrekalkulering krever `--rebuild`.
