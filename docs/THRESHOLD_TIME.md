# Tid nær terskelpuls

`GET /api/activities/{activity_id}/threshold-time` er skrivebeskyttet. Endepunktet beregner registrert tid med puls nær historisk LT2 for én løpeaktivitet. Det skriver ikke til databasen, kaller ikke Garmin og leser ikke aktivitetslisten.

Dette er ikke en historisk dose-respons-analyse, og målingen endrer ikke øktklassifisering, pulssoner, TSS, coaching eller readiness. Den historiske sammenhengen mellom ukentlig tid nær terskelpuls og senere løpsfart, og dekningsdiagnostikken for FIT-tidsserier og historisk LT2, er beskrevet i `docs/THRESHOLD_TIME_RESPONSE.md`.

## Forskjell fra eksisterende intensitetsfordeling

Coachinganalysen deler tid i tre soner: under eller lik LT1, over LT1 til og med LT2, og over LT2. LT1 estimeres som 85 prosent av LT2 når direkte LT1 mangler. Den eksisterende beregningen slipper rader uten puls før tidsavstanden måles, klipper tidssteg til høyst 10 sekunder, gir siste måling en reservvarighet og kan bruke gjennomsnittspuls for hele økten når tidsserien mangler.

Den nye målingen bruker bare individuelle pulsmålinger. Den har ingen LT1-grense, ingen reserve fra gjennomsnittspuls og ingen konstruert varighet etter siste måling. Tid under 92 prosent av LT2 kalles ikke rolig løping, og tid over LT2 kalles ikke VO2-trening.

Intervallintensiteten bruker de samme prosentgrensene på gjennomsnittspuls i arbeidsdrag. Denne leveransen bruker grensene på hver gyldig pulsmåling i hele løpeaktiviteten. Det er en ny operativ heuristikk.

## Pulsgrenser

Konstantene er de samme som i intervallintensiteten:

- `THRESHOLD_LIKE_MIN_LT2_PCT = 92.0`
- `THRESHOLD_LIKE_MAX_LT2_PCT = 100.0`

`near_lt2_time_seconds` er registrert tid der pulsen er minst 92 prosent og høyst 100 prosent av historisk LT2, inklusive begge grensene.

Kategoriene er gjensidig utelukkende:

- `BELOW_NEAR_LT2`: puls under 92 prosent av LT2
- `NEAR_LT2`: puls fra 92 til og med 100 prosent av LT2
- `ABOVE_LT2`: puls over 100 prosent av LT2
- `UNKNOWN`: sammenhengende tid uten gyldig puls

Når pulsmålingene er heltall, vises nedre grense som minste heltall som oppfyller 92 prosent. For LT2 170 bpm er 92 prosent 156,4 bpm, så visningen er 157–170 bpm. Selve beregningen bruker den eksakte prosentgrensen.

Dette er ikke fysiologisk dokumentert tid ved laktatterskel, og skal ikke omtales som faktisk terskeltid uten den presiseringen.

## Historisk LT2

LT2 hentes med `threshold_history_rows()`, `thresholds_on_local_day()` og `activity_local_date()`. Verdien er siste dokumenterte LT2 med lokal observasjonsdato på eller før aktivitetsdatoen. Samme avrunding som klassifiseringen brukes: LT2 rundes til nærmeste hele slag.

Fremtidige terskelverdier brukes ikke. Dagens LT2 brukes ikke som reserve. LT2 estimeres ikke fra alder eller makspuls. Mangler historisk LT2, er status `INSUFFICIENT_DATA` og tidsfeltene er tomme, ikke null sekunder.

Eldre observasjoner forkastes ikke automatisk. `lt2_age_days` viser hvor gammel observasjonen var på aktivitetsdatoen. En eldre LT2 kan gjøre pulsgrensene mindre presise dersom terskelpulsen senere har endret seg.

## Tidsvekting

Normaliserte FIT-rader leses for den åpne aktiviteten. Gyldig puls ved tidspunkt `t` representerer intervallet frem til neste måling når avstanden er større enn 0 og høyst `MAX_GAP_SECONDS` (5 sekunder), samme grense som i segmentanalysen.

Siste måling gir ingen ekstra varighet. Sampling antas ikke å være ett punkt per sekund.

Ugyldige pulsrader fjernes ikke før tidsavstanden beregnes. Ellers kunne en gyldig måling dekket et intervall som egentlig manglet puls.

Avstand over 5 sekunder tilordnes ikke en intensitetskategori. Den telles som `data_gap_seconds`. Avbruddet klassifiseres verken som treningspause eller som aktiv trening. `POSSIBLE_AUTOPAUSE` settes bare når registrert eller observert forløpt tid er klart lengre enn aktivitetsvarigheten og det samtidig finnes slike avbrudd.

## Puls og datakvalitet

Gyldig puls er et endelig tall fra og med `HR_MIN_BPM` 40 til og med `HR_MAX_BPM` 230, samme grenser som segment- og FIT-intervallanalysen. Manglende puls, `NaN`, uendelig, null, negative verdier og verdier utenfor intervallet gir `UNKNOWN` for det sammenhengende intervallet.

Manglende tidsstempel fjernes etter at antallet er registrert. Dupliserte tidsstempler beholder siste rad. Uordnet tidsserie sorteres. Begge deler flagges.

## Dekning

Skill mellom:

- Forløpt tid: siste minus første gyldige tidsstempel i tidsserien
- Registrert aktivitetsvarighet: aktivitetens lagrede `duration`
- Gyldig observert pulstid: summen av sammenhengende intervaller med gyldig puls
- Tidsavbrudd: intervaller lengre enn 5 sekunder
- Manglende pulstid: sammenhengende intervaller uten gyldig puls

`below_near_lt2_seconds + near_lt2_time_seconds + above_lt2_time_seconds = valid_hr_seconds`.

Prosentandelene `near_lt2_share_pct` og `above_lt2_share_pct` bruker gyldig observert pulstid som nevner.

Når aktivitetsvarigheten finnes, er den dekningsgrunnlaget (`ACTIVITY_DURATION`). Pulsdekningen er gyldig pulstid delt på denne varigheten. Avvik skjules ikke ved å korte ned tidsserien. Når bare tidsseriens tidsrom kan brukes, er grunnlaget `TIMESERIES_SPAN`.

Operative kvalitetsgrenser:

- `GOOD`: minst 95 prosent gyldig pulsdekning
- `MODERATE`: minst 80 prosent
- `LOW`: noe gyldig pulstid, men under 80 prosent
- `MISSING`: ingen beregnbar måling
- `UNCERTAIN`: dekningsgrunnlaget mangler eller aktivitetsvarighet og observert tid avviker med mer enn 5 prosent

Manglende grunnlag returnerer ikke null sekunder nær LT2. Null sekunder returneres bare når gyldig pulstid finnes og ingen av den ligger i intervallet.

## Avgrensning

Målingen gjelder hele løpeaktiviteten. Rolige turer, langturer, tempo, terskel, VO2-intervaller og konkurranser kan alle ha registrert tid i pulsintervallet. Økttype og arbeidsdrag begrenser ikke utvalget.

Puls kan forbli høy i restitusjon og reagere forsinket i starten av et arbeidsdrag. Registrert tid nær terskelpuls er derfor ikke det samme som arbeidstid ved terskelintensitet.

## Visning

Aktivitetsdetaljene viser seksjonen «Tid nær terskelpuls» under øktklassifiseringen. Aktivitetslisten henter ikke målingen.

Samme svar kan inneholde `intensity_distribution`. Den tredelte fordelingen er beskrevet i `docs/THREE_ZONE_INTENSITY.md`. De eksisterende terskeltidsfeltene er uendret.
