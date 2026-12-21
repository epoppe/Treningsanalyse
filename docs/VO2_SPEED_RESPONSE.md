# VO2-intervalløkter og fart ved samme puls

`GET /api/analysis/personal/vo2-speed-response` er en skrivebeskyttet, eksplorativ analyse av sammenhengen mellom antall klassifiserte VO2-intervalløkter og senere endring i observert løpsfart ved konstant puls. Den bygger på `docs/LOAD_SPEED_RESPONSE.md` og `docs/THRESHOLD_SPEED_RESPONSE.md`. Felles lasting og historisk klassifisering ligger i `classified_session_basis`. Samme grunnlag brukes av `docs/EASY_VOLUME_SPEED_RESPONSE.md`. Analysen skriver ingenting og kaller ikke Garmin. Detaljvisningen kan vise de gyldige blokkene som punkter med `vo2_session_count` mot `speed_change_pct`.

## Parametere

Samme parametere som terskelanalysen: `target_hr_bpm` med standard 150, `months` med standard 36, og `as_of_date`. `use_fit_interval_fallback` og `use_manual_session_reviews` er valgfrie og `false` som standard, og de virker uavhengig av hverandre. Se `docs/SESSION_TYPE_REVIEW.md`.

## Analyseblokker

Blokkene, hastighetsobservasjonene, pulsgrensene og prestasjonsendringen er de samme som i terskelanalysen: 21 dager referanse, 28 dager belastning og 21 dager oppfølging.

## VO2-økter

Bare `session_type == "vo2_intervals"` telles. En aktivitet telles én gang uavhengig av antall arbeidsdrag. Threshold, tempo, anaerobic, race, mixed og long_aerobic telles ikke.

LT1 og LT2 velges etter lokal observasjonsdato, på samme måte som i terskelanalysen. Fremtidige terskler brukes ikke.

`total_running_duration_minutes` er samlet løpstid, ikke tid ved VO2max. Klassifiseringen er ikke dokumentert tid ved VO2max og ikke fysiologisk bekreftet VO2max-trening.

## Hva klassifisereren faktisk gjør

`SessionClassifierService` legger til kandidaten `vo2_intervals` bare når intervallstrukturen har kvalitet `STRONG` eller `MODERATE`, minst tre arbeidsdrag skilt av restitusjon, minst to mellomliggende restitusjonsperioder og intensitetsklassen `HIGH_INTENSITY`. Reglene står i `docs/INTERVAL_STRUCTURE.md`. Terskellignende arbeidsdrag kan bidra til `threshold` og gir ikke `vo2_intervals` fra intervallregelen alene. Klassifiseringen er ikke målt oksygenopptak og ikke dokumentert tid ved VO2max.

Per aktivitet returneres `classification_confidence`, `classification_evidence`, `detected_work_repeats`, `candidate_work_laps`, `detected_recovery_segments`, `interval_structure_quality`, `interval_structure_flags`, `interval_intensity_class`, `interval_intensity_quality`, `median_work_hr_bpm`, `median_work_hr_relative_to_lt2_pct`, `work_hr_coverage_pct`, `work_bouts_above_lt2_pct`, `interval_intensity_flags`, `lap_data_available` og `historical_thresholds_available` når grunnlaget finnes. Manglende verdier konstrueres ikke.

## Kjente forvekslinger

Karakterisering etter intervallstrukturen:

- Automatiske kilometerrunder med rolig puls under LT1 gir ingen arbeidsdrag.
- Sammenhengende løping med puls i terskelsonen og automatiske kilometerrunder gir arbeidskandidater, men ett arbeidsdrag og ingen restitusjon. Slutttypen blir ikke `vo2_intervals` av intervallregelen.
- Terskelintervaller med pauser og arbeidsdragspuls mellom 92 og 100 prosent av LT2 blir `threshold` i den karakteriserte økten, ikke `vo2_intervals`.
- Sammenhengende tempoløping uten intervallrunder blir `tempo`.
- Navn som matcher konkurransemønsteret, for eksempel `10k race`, blir `race` selv om rundene lignet intervaller.
- Navnet `Oslo Maraton` matcher ikke mønsteret, fordi mønsteret leter etter `marathon`. Med intervallignende runder og pauser ble den karakteriserte økten `mixed`, ikke `vo2_intervals`.
- Progressiv økning av puls over kilometerrunder gir arbeidskandidater slått sammen uten restitusjon, og slutttypen blir ikke `vo2_intervals` av intervallregelen.

Like kilometerrunder alene avviser ikke intervalltrening. Dersom arbeid og pause ligger inne i samme automatiske runde, kan strukturen ikke leses ut. En økt som ender som `mixed` eller `race` telles ikke. Intervallstruktur er ikke bevis på tid ved VO2max.

## Kvalitet og sammenheng

En blokk må være godkjent av load-speed-response, ha minst én løpeaktivitet, minst 80 prosent klassifiseringsdekning og dokumenterbar historisk klassifisering. Ekskludering skiller mellom ingen løpeaktiviteter, manglende klassifisering, manglende historiske terskler og utilstrekkelig dekning.

Spearman beregnes mellom `vo2_session_count` og `speed_change_pct` ved minst 8 gyldige blokker, minst 3 ulike VO2-antall og variasjon i fartsendringen. Leave-one-out gjenbrukes.

Samme gyldige blokker brukes til korrelasjon mot gjennomsnittlig ukentlig TSS og mot antall terskeløkter. Absolutt korrelasjon på minst 0,7 gir `HIGH_LOAD_CONFOUNDING_RISK` eller `HIGH_THRESHOLD_CONFOUNDING_RISK`. Dette er operative heuristikker. Konstant antall terskeløkter gir ingen korrelasjon, ikke null. Samvariasjon isolerer ikke en selvstendig fysiologisk effekt.

## Begrensninger

Analysen viser historisk samvariasjon og ikke årsak. Den rangerer ikke treningstyper, beregner ikke optimal øktfrekvens og gir ingen treningsanbefaling.
