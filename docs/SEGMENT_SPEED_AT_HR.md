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

## Valgfri standardisering

`adjustment_mode` kan være `observed`, `temperature` eller `combined`. Standard er `observed`, og da er svaret det samme som den observerte analysen.

I `temperature` og `combined` standardiseres pulsen først med de eksisterende individuelle modellene. Deretter grupperes segmentets opprinnelige målte hastighet etter standardisert puls. Pulsforskjellen konverteres ikke til fart, og det brukes ingen generell sammenheng mellom slag og km/t.

Referansen er 10 °C. Kombinert modus bruker i tillegg 0 % stigning. Temperaturmodus bruker ikke stigningsmodellen.

Et segment standardiseres bare når farten ligger innenfor en eksisterende hastighetsmodell, `SPEED_TOLERANCE_KMH = 0.2`. Fart mellom modellene, for eksempel 11,4 km/t, merkes `SPEED_OUTSIDE_MODEL_SUPPORT`. Fart utenfor 9–16 km/t merkes `NO_SPEED_MODEL`. Koeffisienter interpoleres ikke, og nærmeste heltallshastighet brukes ikke utenfor toleransen.

Øvrige årsaker til at et segment ikke standardiseres er `TEMPERATURE_MODEL_UNAVAILABLE`, `GRADE_MODEL_UNAVAILABLE`, `INSUFFICIENT_MODEL_QUALITY`, `MISSING_TEMPERATURE` og `CORRECTION_OUT_OF_RANGE`. Segmenter utenfor modellens 24-månedersvindu merkes `OUTSIDE_MODEL_PERIOD`.

Tre serier beregnes:

- observert fart ved målt puls, på hele det opprinnelige grunnlaget
- observert fart ved målt puls, begrenset til segmenter som kan standardiseres
- observert fart gruppert etter standardisert puls

De to siste seriene bruker samme kvalifiserte grunnlag før pulsgrupperingen. Segmenter kan flytte seg mellom pulsintervall etter standardisering. Antall segmenter og aktiviteter som går inn og ut av hvert intervall rapporteres.

Modellene trenes på det samme 24-månedersvinduet som slutter dagen før referansedagen. Valgt grafperiode endrer ikke modellgrunnlaget. Ved 36 måneders historikk vises ingen standardiserte estimater for måneder utenfor vinduet.

Et standardisert månedspunkt krever minst tre aktiviteter, minst 60 prosent aktivitetsdekning og minst 60 prosent segmentdekning. Nevneren er månedens opprinnelige brukbare segmentgrunnlag, ikke bare de segmentene som ble justert. Hvis medianfarten blant kvalifiserte segmenter avviker med minst 0,5 km/t fra medianen i det samlede grunnlaget, skjules de standardiserte estimatene.

Sammenligningen av første og siste tremånedersperiode bruker standardisert fart. Den krever minst 60 prosent aktivitetsdekning og minst 60 prosent segmentdekning i begge periodene. Nevneren er periodens opprinnelige brukbare grunnlag. Er dekningen for lav, skjules de standardiserte estimatene og sammenligningen regnes ikke som sammenlignbar. Den regnes heller ikke som sammenlignbar hvis standardisert medianpuls avviker med mer enn 1,5 slag, eller hvis aktivitetsdekningen avviker med mer enn 20 prosentpoeng.

Analysen er retrospektiv og modellbasert. Standardisert fart er ikke en direkte måling av fysisk kapasitet.
