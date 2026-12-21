# Valgfri FIT-reservekilde for intervallstruktur

`interval_structure_resolver.py` velger mellom rundebasert struktur og FIT-tidsserie. Deteksjonsalgoritmene i `interval_structure.py`, `fit_interval_structure_service.py` og `interval_intensity.py` er uendret i denne leveransen.

Funksjonen er av som standard. Coaching, readiness og øvrige analyser bruker fortsatt bare rundedata.

## Aktivering

Query-parameteren `use_fit_interval_fallback` kan settes på:

- `GET /api/analysis/personal/threshold-speed-response`
- `GET /api/analysis/personal/vo2-speed-response`
- `GET /api/analysis/personal/easy-volume-speed-response`

Standardverdien er `false`. Da er klassifisering, analyseblokker og beregninger de samme som før, og FIT leses ikke for intervalldeteksjon.

`use_manual_session_reviews` er en egen valgfri parameter på de samme endepunktene. Den endrer ikke FIT-reservekilden. Se `docs/SESSION_TYPE_REVIEW.md`. Treningsresponsoversikten på fanen Personlig kan aktivere reservekilden og vise `interval_source_summary`. Aktivering betyr ikke at FIT faktisk ble brukt.

Sammenligning:

```text
/api/analysis/personal/vo2-speed-response?months=36&target_hr_bpm=150
/api/analysis/personal/vo2-speed-response?months=36&target_hr_bpm=150&use_fit_interval_fallback=true
```

Når parameteren er `true`, returneres `interval_source_summary`. VO2-analysens `classification_diagnostics` får kildefeltene.

## Prioritering

Kilder: `ACTIVITY_LAPS`, `FIT_TIMESERIES`, `NONE`.

- Rundedata `STRONG` eller `MODERATE`: rundene brukes. FIT leses ikke.
- Rundedata `WEAK`, `UNKNOWN` eller manglende runder: FIT vurderes bare når reservekilden er aktivert.
- FIT brukes bare når FIT-strukturen er `STRONG`, har minst tre arbeidsdrag og minst to pauser, har minst 80 prosent hastighetsdekning, og ikke har `POSSIBLE_TERRAIN_INFLUENCE`, `POSSIBLE_STOP_AND_GO`, `SIGNIFICANT_DATA_GAPS` eller `INSUFFICIENT_SPEED_DATA`.
- Ellers beholdes det rundebaserte resultatet.

Arbeidsdrag fra de to kildene slås ikke sammen. Hver aktivitet klassifiseres én gang.

Valgt struktur sendes til `assess_interval_intensity` med historiske LT1 og LT2. Intensitetsreglene er de samme som for runder. Tydelig FIT-struktur uten gyldig puls blir `MODERATE` i detektoren og brukes ikke som reservekilde. Den kan rapporteres diagnostisk, men utløser ikke alene `threshold` eller `vo2_intervals`.

## Diagnostikk

Per aktivitet, når reservekilden er aktivert:

- `interval_structure_source`
- `lap_structure_quality`
- `fit_structure_quality`
- `fit_fallback_attempted`
- `fit_fallback_used`
- `fit_fallback_reason`
- `selected_work_repeats`
- `selected_recovery_segments`
- `interval_intensity_class`
- `interval_intensity_quality`

`fit_structure_quality` er `null` når FIT ikke er analysert.

Årsakskoder: `LAP_STRUCTURE_SUFFICIENT`, `FIT_FALLBACK_DISABLED`, `MISSING_LAP_DATA`, `WEAK_LAP_STRUCTURE`, `FIT_STRUCTURE_SELECTED`, `FIT_DATA_UNAVAILABLE`, `FIT_STRUCTURE_INSUFFICIENT`, `FIT_QUALITY_REJECTED`, `FIT_PROCESSING_ERROR`.

Samlet oppsummering telles per unik løpeaktivitet i analysevinduet. Aktiviteter uten historiske terskler inngår i nevneren, men FIT leses ikke for dem fordi klassifiseringen allerede er ukjent.

## Ytelse

FIT-behovet avgjøres fra rundene før parquet leses. Aktuelle aktivitets-ID-er leses med ett filtrert oppslag. Hver FIT-tidsserie analyseres høyst én gang per klassifisering. Manglende FIT caches ikke permanent.

Cache-nøkkelen skiller `use_fit_interval_fallback`, `INTERVAL_STRUCTURE_VERSION`, `FIT_INTERVAL_STRUCTURE_VERSION`, `INTERVAL_INTENSITY_VERSION` og `interval-source-v1`.

En feil i én tidsserie stopper ikke resten av analysen. Loggen inneholder aktivitets-ID og feiltype, ikke rå treningsdata.

## Begrensninger

Reservekilden er konservativ. `MODERATE` FIT, kupert løping og stopp-og-kjør overstyrer ikke rundene. Flere identifiserte intervalløkter er ikke dokumentasjon på høyere treffsikkerhet.
