# Intervallstruktur fra rundedata

`SessionClassifierService` bruker `analyze_interval_structure` til å skille arbeidsdrag og restitusjonsperioder før kandidaten `vo2_intervals` kan legges til. En selvstendig detektor for normaliserte FIT-tidsserier er beskrevet i `docs/FIT_INTERVAL_STRUCTURE.md`. Klassifisereren bruker den ikke ennå. Analysen leser eksisterende `ActivityLap`-rader. Den skriver ingenting, synkroniserer ikke Garmin og endrer ikke FIT-normalisering.

Strukturversjonen er `work-recovery-v1`. Intensitetsversjonen er `work-intensity-v1`. Klassifiseringscachen tar med begge, slik at et tidligere resultat ikke gjenbrukes etter algoritmeendringen.

## Datagrunnlag

Rundene sorteres etter `lap_number`, deretter `start_time`. Duplikate rundenumre beholder første runde etter denne sorteringen. Uordnet rekkefølge og duplikater flagges.

Brukte felt:

- `lap_number`
- `start_time`
- `end_time`
- `duration` i sekunder
- `distance` i meter
- `average_speed` i m/s
- `average_heart_rate` i slag per minutt
- `max_heart_rate` finnes i modellen, men brukes ikke i denne heuristikken

`max_speed`, kadens, høyde og effekt brukes ikke. En runde antas ikke å være manuell eller automatisk uten et diagnostisk mønster.

Hastighet er `average_speed` når verdien er endelig og minst null, inkludert stående pause med hastighet null. Mangler hastigheten, og både distanse og varighet er positive, brukes `distance / duration`. Manglende målinger konstrueres ikke. NaN, uendelig, negative verdier og ugyldige tall flagges som `INVALID_LAP_VALUES` og brukes ikke. En ugyldig hastighet erstattes ikke av utledet hastighet.

Et tidsgap over 5 sekunder mellom `end_time` og neste `start_time` flagges som `UNEXPLAINED_TIME_GAP`. Gapet regnes ikke som dokumentert restitusjon.

## Tidligere regel

Den forrige `_interval_structure` krevde minst fire runder. Hver runde med puls og varighet på minst 60 sekunder ble telt som ett arbeidsdrag når pulsen var minst 97 prosent av LT2, eller lå over LT1 og høyst 102 prosent av LT2. Minst tre slike runder kunne gi kandidaten `vo2_intervals`. Veksling mellom arbeid og restitusjon ble ikke krevd. Sammenhengende løping med automatiske kilometerrunder kunne derfor telle som flere arbeidsdrag.

Kandidatregelen for arbeidsrunde er beholdt. Minimumsvarigheten på 60 sekunder er beholdt. Skillet mellom terskelintervaller og VO2-intervaller er ikke endret.

## Arbeidsdrag og restitusjon

En kandidat til arbeidsdrag er fortsatt en runde med gyldig puls og varighet på minst 60 sekunder etter pulsregelen over. Sammenhengende kandidatrunder slås sammen til ett arbeidsdrag.

En runde som ellers ville vært arbeidskandidat, behandles som restitusjon når varigheten er minst 20 sekunder og hastigheten faller minst 20 prosent mot en tilgrensende arbeidskandidat, eller hastigheten er null. Dette dekker puls som henger etter et tydelig fartfall.

En restitusjonsperiode mellom to arbeidsdrag krever samlet varighet på minst 20 sekunder. Flere rolige runder i samme pause telles som én periode. Oppvarming før første arbeidsdrag og nedjogging etter siste arbeidsdrag telles ikke som mellomliggende restitusjon.

Restitusjon er dokumentert når:

- hastigheten faller minst 20 prosent mot et tilgrensende arbeidsdrag, eller hastigheten er null, eller
- hastighet mangler og gjennomsnittspulsen faller minst 8 slag per minutt

Når hastighet finnes og ikke faller nok, er pulsfall alene ikke restitusjon. Når hastighet mangler, kan pulsfall brukes som svakere evidens.

Et gap som ikke oppfyller restitusjonskravet, slår arbeidsdragene sammen igjen. `work_repeats` er derfor antall arbeidsdrag som er skilt av dokumentert restitusjon, ikke antall harde runder.

## Tydelig intervallstruktur

Tydelig intervallstruktur krever:

- minst tre separate arbeidsdrag
- minst to mellomliggende restitusjonsperioder
- kvalitetsnivå `STRONG` eller `MODERATE`

Kandidaten `vo2_intervals` fra intervallregelen krever i tillegg intensitetsklassen `HIGH_INTENSITY`. `THRESHOLD_LIKE` kan bidra til kandidaten `threshold`. Andre klassifiseringsregler er uendret. Manglende intervallstruktur gjør ikke økten til rolig løping av seg selv. Konkurransenavn, soner og training effect vurderes som før. En tydelig konkurranse returneres fortsatt som `race` før intervallkandidatene. Høyeste poengsum vinner, og to kandidater innen 8 prosent kan bli `mixed`.

## Kvalitet

`STRONG`: minst tre arbeidsdrag, minst to mellomliggende restitusjoner, restitusjon mellom hvert par av arbeidsdrag, og alle disse restitusjonene er støttet av hastighet.

`MODERATE`: samme veksling, men minst én restitusjon er bare støttet av pulsfall fordi hastighet mangler.

`WEAK`: det finnes arbeidskandidater, men ikke den dokumenterte vekslingen.

`UNKNOWN`: for få runder, manglende LT1 eller LT2, eller ingen arbeidskandidater.

## Flagg

- `POSSIBLE_AUTO_LAPS`: minst 80 prosent av rundene har distanse innen 50 meter fra 1000 meter, ingen restitusjonsperioder er funnet, og hastighetsvariasjonen er høyst 0,08 eller hastighet mangler. Like kilometerrunder alene diskvalifiserer ikke intervalltrening. `5 x 1000 m` med dokumenterte joggepauser kan fortsatt være intervallstruktur.
- `CONTINUOUS_HIGH_INTENSITY`: minst tre arbeidskandidater, ingen restitusjon, og ett sammenhengende arbeidsdrag.
- `NO_RECOVERY_PATTERN`: minst tre arbeidskandidater og ingen restitusjonsperioder.
- `INSUFFICIENT_LAP_DATA`: utilstrekkelig eller ugyldig grunnlag.
- `CLEAR_WORK_RECOVERY_PATTERN`: dokumentert veksling med kvalitet `STRONG` eller `MODERATE`.
- `UNORDERED_LAPS`, `DUPLICATE_LAPS`, `INVALID_LAP_VALUES`, `UNEXPLAINED_TIME_GAP`: datakvalitet.

## Diagnostikk

`classified_session_basis` og VO2-analysen gjenbruker samme intervallresultat. Eksisterende felt er beholdt. Nye felt er `candidate_work_laps`, `detected_recovery_segments`, `interval_structure_quality` og `interval_structure_flags`. `detected_work_repeats` er antall arbeidsdrag skilt av restitusjon.

Intervallanalysen caches på klassifisererinstansen per aktivitet, terskler og versjon. Andre kall for samme aktivitet beregner den ikke på nytt og gjør ikke et nytt rundeoppslag når resultatet allerede finnes.

## Arbeidsintensitet

`assess_interval_intensity` vurderer bare identifiserte arbeidsdrag. Oppvarming, nedjogging og restitusjon inngår ikke. Når et drag består av flere arbeidsrunder, er pulsen varighetsvektet. Uvektet gjennomsnitt av runder med ulik varighet brukes ikke.

Per arbeidsdrag lagres `duration_seconds`, `average_hr_bpm`, `average_speed_mps`, `hr_relative_to_lt2_pct` og `hr_data_coverage_pct`. Hastighet brukes ikke som fysiologisk terskel.

Tydelig intensitetsvurdering krever minst tre arbeidsdrag, minst tre drag med gyldig puls, minst 80 prosent pulsdekning av samlet arbeidsvarighet, gyldig historisk LT2 og struktur `STRONG` eller `MODERATE`. Dekning på nøyaktig 80 prosent er tilstrekkelig. LT1 kan mangle når LT2 er gyldig. LT1 større enn eller lik LT2, manglende LT2, NaN og uendelig gir `UNKNOWN`. Manglende puls er ikke det samme som lav intensitet.

Kategoriene er interne:

- `THRESHOLD_LIKE`: median dragpuls fra 92 til 100 prosent av LT2, minst 60 prosent av gyldige drag i dette området, og ikke mer enn 50 prosent av dragene over LT2.
- `HIGH_INTENSITY`: median dragpuls over 102 prosent av LT2, og minst 60 prosent av gyldige drag over LT2.
- `BELOW_THRESHOLD`: median dragpuls under 92 prosent av LT2, og minst 60 prosent av gyldige drag under 92 prosent.
- `AMBIGUOUS`: median mellom 100 og 102 prosent av LT2, spredning over 8 prosentpoeng mellom dragene, motstridende signaler, eller korte drag der lav gjennomsnittspuls ikke er sikkert grunnlag.
- `UNKNOWN`: manglende eller ugyldige terskler, for svak struktur, for få gyldige drag eller pulsdekning under 80 prosent.

Justering fra første utkast: «tydelig dominans» over LT2 er satt til mer enn 50 prosent av gyldige drag. Stor variasjon er satt til mer enn 8 prosentpoeng mellom laveste og høyeste dragpuls relativt til LT2. Dette er operative heuristikker, ikke kalibrerte fysiologiske grenser.

Arbeidsdrag kortere enn 120 sekunder flagges med `SHORT_INTERVAL_HR_LAG_RISK`. Lav eller terskelnær gjennomsnittspuls på slike drag gir `AMBIGUOUS`, ikke sikker terskel eller lav intensitet. Høy gjennomsnittspuls over 102 prosent av LT2 kan fortsatt gi `HIGH_INTENSITY`, fordi pulsforsinkelse ville ha senket gjennomsnittet. Maksimalpuls fra ett drag brukes ikke som selvstendig bevis.

Ved `THRESHOLD_LIKE` opprettes ikke `vo2_intervals` fra intervallstrukturen. Hvis pulssonen allerede har gitt terskelkandidaten, legges intervall-evidensen til uten å øke poengsummen. Ved `HIGH_INTENSITY` kan `vo2_intervals` opprettes som før. `BELOW_THRESHOLD`, `AMBIGUOUS` og `UNKNOWN` oppretter verken VO2- eller terskelkandidat fra intervallstrukturen alene.

Diagnostikken har `interval_intensity_class`, `interval_intensity_quality`, `median_work_hr_bpm`, `median_work_hr_relative_to_lt2_pct`, `work_hr_coverage_pct`, `work_bouts_above_lt2_pct` og `interval_intensity_flags`. Klassifisert VO2-trening er ikke målt oksygenopptak.

Samlet arbeidstid, delvis varighet og listen over arbeidsdrag vises på aktivitetsdetaljen fra det samme intervallresultatet. Se `docs/INTERVAL_WORK_SUMMARY.md`. Arbeidstid er ikke det samme som registrert tid over LT2, og ingen av delene er målt tid ved VO2max.

## Konsekvens

Endringen gjelder intervallstrukturen og, når den endrer hvilken kandidat som vinner, endelig `session_type`.

Forventet endring i intervallstruktur:

- Sammenhengende terskel, tempo, progressiv løping og konkurranse med kilometerrunder får arbeidskandidater slått sammen til ett drag og kvalitet `WEAK` når restitusjon mangler.
- Økter med dokumentert arbeid–pause–arbeid beholder intervallstruktur. Uten rundhastighet kan kvaliteten bli `MODERATE`.
- Terskelintervaller med pauser beholder intervallstrukturen fra forrige leveranse.

Intensitetsvurderingen kan endre endelig `session_type` uten å endre `work_repeats` eller restitusjonsperiodene:

- Terskelintervaller med dragpuls mellom 92 og 100 prosent av LT2 kan gå fra `vo2_intervals` til `threshold`.
- Høyintensive intervaller med median dragpuls over 102 prosent av LT2 kan fortsatt bli `vo2_intervals`.
- Grenseområdet, stor variasjon og korte drag med lav gjennomsnittspuls gir ikke VO2-kandidat fra intervallstrukturen alene. Sluttypen følger da øvrige kandidater og kan bli `threshold`, `mixed`, `tempo` eller en annen eksisterende type.
- Konkurranser med navnetreff forblir `race`.

Terskelanalysen teller bare `threshold`. VO2-analysen teller bare `vo2_intervals`. En økt som flyttes fra VO2 til terskel, øker terskeltallet og reduserer VO2-tallet i samme belastningsperiode. `mixed` og `unknown` telles i ingen av dem. Volumanalysen påvirkes bare dersom en økt ender som rolig type, noe denne regelen ikke tvinger frem.

TSS, observerte pulsverdier, hastigheter, analyseblokkenes datogrenser og beregnede prestasjonsendringer endres ikke. Arbeid og pause identifiseres som før.

Lokal database ved denne leveransen hadde 192 aktiviteter, 0 runder og 0 rader i terskelhistorikk. Det finnes derfor ikke reelle historiske rundedata å sammenligne gammel og ny klassifisering mot. Overgangstabell og antall endrede klassifiseringer rapporteres ikke. Endret klassifisering er ikke dokumentert bedre treffsikkerhet.

## Begrensninger

Dersom Garmin bare har registrert sammenhengende kilometerrunder, ligger arbeid og pause ofte inne i samme runde. Da kan ikke separate arbeidsdrag og restitusjonsperioder leses ut av rundene. Analysen krever ikke at runden er merket som manuell.

Korte intervaller under 60 sekunder er ikke med. Puls uten hastighet gir bare `MODERATE` restitusjon. `comparable_session_service` har fortsatt en egen hastighetsregel for sammenlignbare økter. Den regelen er ikke endret i denne leveransen.

Gjennomsnittspuls per arbeidsdrag kan undervurdere intensiteten, særlig på drag under 120 sekunder. Puls i grenseområdet mellom 100 og 102 prosent av LT2, økter med stor spredning mellom dragene, og økter med pulsdekning under 80 prosent forblir usikre. En runde uten puls inngår ikke som arbeidskandidat, så manglende rundepuls kan dele opp et drag før intensiteten vurderes.
