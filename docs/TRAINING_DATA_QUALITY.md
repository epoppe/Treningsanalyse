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
