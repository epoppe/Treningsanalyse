# Metrikk-avhengighetsgraf

Avledede metrikker (lag 3) avhenger av normaliserte skalarer og FitSeries (lag 2).
Grafen brukes til omberegning og cache-invalidation.

```
Lag 2 inputs          →    Lag 3 metrikker
original_tss, IF, puls, terskel, varighet → TSS
fit_series, mass_kg, aktivitetstype, …    → power → EF
```

## Kode

| Modul | Rolle |
|-------|--------|
| `app/metrics/dependency_graph.py` | Graf + `dependents_of` / `invalidate_plan_for_changed_inputs` |
| `app/cache/cache_manager.py` | `invalidate_activity(activity_id, cache_types=…)` |
| `SyncMetricsService` | Invaliderer TSS/power-cache etter vellykket metrics-commit |

## Eksempel

```python
from app.metrics import invalidate_plan_for_changed_inputs

plan = invalidate_plan_for_changed_inputs(["lactate_threshold_heart_rate", "fit_series"])
# metrics_to_recompute: TSS, power, splits, EF, …
# cache_types_to_invalidate: tss, power
```

## Regler

- Nye avledede metrikker skal legges inn i `METRIC_DEPENDENCIES`
- Proveniens-nøkler (`ALGORITHM_VERSIONS`) skal ha tilsvarende graf-node
- Cache-mapping (`METRIC_TO_CACHE_TYPE`) kun for metrikker som speiles i Redis/minne

## Aktivitetscache

- Én plass per metrikk og aktivitet (`metrics:v2:<type>:<id>`) i minne og Redis.
  Verdien brukes bare ved eksakt likt fingeravtrykk. Tidligere ID-nøkler leses
  ikke. Invalidering krever verken nøkkelsøk eller sletting av andre aktiviteter.
- `PowerService` sjekker aktivitetstype og leser gjeldende FIT-serie før oppslag.
  Fingeravtrykket dekker algoritmeversjon, effektiv masse, aktivitetens skalarer i
  grafen og en SHA-256 av sorterte FIT-rader med tid, fart, stigning, vertikal
  oscillasjon og kontakt med bakken. Endret Polars-format kan gi en ny beregning.
  Eksplisitt `mass_kg` er en simulering. Standardberegningen fyller bare manglende
  effekt og erstatter ikke historiske målinger.
- `BulkProcessor` bruker `persist_activity_load` direkte for TSS. Denne sjekker
  versjon og kildehash og beholder historikk. EPOC er ikke TSS. Dagsbelastning og
  revisjoner lagres sammen; bare endrede aktiviteters TSS-cache slettes etter commit.
  Ved `only_missing=True` velges kun aktiviteter uten lagret verdi.

## Tester

```bash
cd backend && PYTHONPATH=. .venv/bin/python -m pytest \
  tests/test_metric_dependency_graph.py tests/test_activity_cache.py \
  tests/test_power_cache.py tests/test_bulk_metric_cache.py -v
```
