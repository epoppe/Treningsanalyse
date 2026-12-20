# Fart ved samme puls

`GET /api/analysis/personal/segment-speed-at-hr` viser observert løpsfart over tid ved faste pulsnivåer. Analysen supplerer puls ved samme løpsfart. Den skriver ingenting, leser ikke FIT-filer og kaller ikke Garmin.

## Grunnlag

Analysen leser lagrede stabile løpssegmenter med `load_stored_segment_rows()`. Segmentene grupperes ikke først etter standardiserte hastigheter. Et segment inngår når aktiviteten er utendørs løping, segmenttilstanden er gjeldende, og segmentet har gyldig puls, gyldig fart, kjent høydegrunnlag, absolutt gjennomsnittsstigning på høyst 1 prosentpoeng, minst 90 prosent pulsdekning og minst 95 prosent fartsdekning.

Pulsnivåene er 120, 130, 140, 150, 160 og 170 slag. Toleransen er `HR_TOLERANCE_BPM = 2`. Et segment med gjennomsnittspuls 148 til 152 inngår i 150 slag. Pulsen avrundes ikke før filtrering. Farten må ligge innenfor segmenteringsalgoritmens område, 2,2–6,0 m/s. Analysen krever ikke at farten ligger nær et helt antall kilometer i timen, og den er ikke begrenset til 9–16 km/t.

## Aggregering

Først beregnes én observasjon per aktivitet og pulsnivå: median hastighet, median faktisk puls, median stigning, median temperatur når den finnes, samlet segmentvarighet, antall segmenter, median plassering i økten og median pulsdrift når den finnes. Deretter er månedens fart medianen av aktivitetsfartene. En langtur med mange segmenter får ikke større vekt enn en kort tur.

Tempo beregnes fra den aggregerte hastigheten med de eksisterende konverteringsfunksjonene. Visningen bruker km/t og min:sek/km.

## Perioder

`months` kan være 3, 6, 12, 24 eller 36. Standard er 12. Bare fullførte kalendermåneder inngår. Referansedagen og senere observasjoner er utenfor. Aktivitetens lokale dato avgjør måneden.

For historikk på minst seks måneder sammenlignes aktivitetsobservasjonene i de første tre fullførte månedene med aktivitetsobservasjonene i de siste tre. Median av månedsmedianer brukes ikke.

```
delta_speed_kmh = recent_speed_kmh - previous_speed_kmh
delta_speed_pct = 100 * delta_speed_kmh / previous_speed_kmh
pace_improvement_seconds_per_km = previous_pace_seconds_per_km - recent_pace_seconds_per_km
```

Positiv `pace_improvement_seconds_per_km` betyr raskere løping. Verdiene avrundes først i visningen.

## Datakvalitet

Antallsgrensene er de samme som i den eksisterende segmentanalysen: under 3 aktiviteter `INSUFFICIENT_DATA`, 3–4 `LOW`, 5–7 `MODERATE`, 8 eller flere `GOOD`.

Kvaliteten kan nedgraderes ved stor fartsspredning, vesentlig stigningsforskjell, vesentlig temperaturforskjell og stor forskjell i segmentenes plassering i økten. Hvis faktisk medianpuls avviker med mer enn 1,5 slag mellom sammenligningsperiodene, merkes sammenligningen som utilstrekkelig sammenlignbar. Da vises ingen tydelig fremgangskonklusjon.

Terskler som er operative heuristikker:

- fart-MAD minst 0,5 km/t
- stigningsforskjell over 0,5 prosentpoeng
- temperaturforskjell over 8 °C, etter `temperature_quality.py`
- forskjell i median plassering i økten over 600 sekunder
- forskjell i median pulsdrift på minst 3 slag

Pulsdrift og plassering i økten registreres som mulig forklaring. Segmenter ekskluderes ikke bare fordi pulsdriften er ugunstig, og farten korrigeres ikke matematisk for pulsdrift.

## Avgrensning

Første versjon bruker observerte verdier. Det er ingen temperaturjustering, ingen stigningsjustering, ingen regresjonsmodell og ingen estimering av manglende måneder.
