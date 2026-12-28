# Tre datalag

Treningsanalyse skiller data i tre lag:

```
Raw Garmin / FIT          (lag 1)
        ↓
Normaliserte objekter     (lag 2)  — Activity ORM + parquet FitSeries
        ↓
Avledede metrikker        (lag 3)  — TSS, power, EF, decoupling, …
```

## Regel

**Beregningskode (lag 3) skal ikke lese Garmin JSON direkte.**

Tillatt i lag 3:
- `Activity`-kolonner (skalarer)
- FitSeries via `layers.normalized.load_fit_series` (parquet)

Ikke tillatt i lag 3:
- `activity.detailed_metrics`
- `summaryDTO` / camelCase Garmin-nøkler (`averageHR`, `enhanced_speed`, …)

## Moduler

| Lag | Kode |
|-----|------|
| 1 Raw | `app/layers/raw_access.py`, sync/FIT-import |
| 2 Normalisert | `app/layers/normalized.py`, `Activity`, parquet |
| 3 Avledet | `analysis_service`, `metrics_service`, `power_service`, PPAP/MCP |

## Grensekontroll

```bash
cd backend && PYTHONPATH=. .venv/bin/python -m pytest tests/test_layer_boundaries.py -v
```

`scan_derived_layer_violations` feiler CI hvis lag 3-moduler igjen leser Garmin JSON.

## Lesing og synk

Vanlige GET-ruter leser lagrede rader. De starter ikke Garmin-synk og skriver ikke. Synk og `fill_gaps=true` på stress- og HRV-range er egne, eksplisitte flyter. Sammensetting av dagens råd ligger i `app/services/today_payload.py`, slik at snapshot-tjenesten ikke importerer HTTP-routeren.

## FIT-normalisering før Parquet

Parsed FIT-records normaliseres i `app/services/fit_record_normalizer.py` før lagring. Ordinær FIT-synk, aktivitetsendepunktet `/api/activities/{id}/details` og materialisering fra rå JSON bruker samme funksjon.

Parquet-skjemaet er uendret. Hastighet tar `enhanced_speed` eller `enhancedSpeed` når verdien er gyldig, også `0.0`, ellers `speed`. Høyde tar `enhanced_altitude` eller `enhancedAltitude` når verdien er gyldig, også `0` og negative høyder, ellers `altitude`. Puls leses fra `heart_rate`, `heartrate` eller `hr`. Distanse leses fra `distance`, `enhanced_distance` eller `enhancedDistance`. Manglende felt blir `None`, ikke kunstig null. Naive FIT-tidsstempler tolkes som UTC. Records uten gyldig timestamp utelates.

Tidligere lagrede aktiviteter skrives ikke om automatisk. Eldre Parquet-filer kan derfor mangle `distance`, ha brukt `speed` selv om `enhanced_speed` fantes, eller ha mistet gyldig `0.0` fordi eldre kode brukte `or`. Ny henting eller synk av samme aktivitet lagrer den felles normaliseringen.

Normalisering av 20 000 syntetiske records tok 0,058 s i median av fem kjøringer, og tiden vokste lineært fra 5 000 til 20 000 records.
