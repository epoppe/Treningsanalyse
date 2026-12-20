# Intervallstruktur fra rundedata

`SessionClassifierService` bruker `analyze_interval_structure` til å skille arbeidsdrag og restitusjonsperioder før kandidaten `vo2_intervals` kan legges til. Analysen leser eksisterende `ActivityLap`-rader. Den skriver ingenting, synkroniserer ikke Garmin og endrer ikke FIT-normalisering.

Versjonen er `work-recovery-v1`. Klassifiseringscachen tar med denne versjonen, slik at et tidligere resultat ikke gjenbrukes etter algoritmeendringen.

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

Kandidaten `vo2_intervals` fra denne regelen krever:

- minst tre separate arbeidsdrag
- minst to mellomliggende restitusjonsperioder
- kvalitetsnivå `STRONG` eller `MODERATE`

Andre klassifiseringsregler er uendret. Manglende intervallstruktur gjør ikke økten til rolig løping av seg selv. Konkurransenavn, soner og training effect vurderes som før. Høyeste poengsum vinner, og to kandidater innen 8 prosent kan bli `mixed`.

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

## Konsekvens

Endringen gjelder intervallstrukturen og, når den endrer hvilken kandidat som vinner, endelig `session_type`.

Forventet endring i intervallstruktur:

- Sammenhengende terskel, tempo, progressiv løping og konkurranse med kilometerrunder får arbeidskandidater slått sammen til ett drag og kvalitet `WEAK` når restitusjon mangler.
- Økter med dokumentert arbeid–pause–arbeid beholder intervallstruktur. Uten rundhastighet kan kvaliteten bli `MODERATE`.
- Terskelintervaller med pauser kan fortsatt få intervallstruktur. De kan fortsatt ende som `vo2_intervals` når ingen sterkere kandidat vinner, fordi terskel-versus-VO2 ikke er endret.

Endelig `session_type` endres bare når `vo2_intervals` tidligere vant eller deltok i `mixed`, og den nye regelen ikke lenger gir kandidaten. Øvrige typer velges av uendrede regler.

TSS, pulsverdier, hastigheter og prestasjonsendring i fart-ved-samme-puls beregnes ikke på nytt her. VO2-, terskel- og volumanalysene kan likevel telle andre økter dersom `session_type` endres. Coachingregler er ikke endret, men tjenester som leser `session_type` kan få et annet grunnlag.

Lokal database ved denne leveransen hadde 192 aktiviteter, 0 runder og 0 rader i terskelhistorikk. Det finnes derfor ikke reelle historiske rundedata å sammenligne gammel og ny klassifisering mot. Antall endrede klassifiseringer rapporteres ikke.

## Begrensninger

Dersom Garmin bare har registrert sammenhengende kilometerrunder, ligger arbeid og pause ofte inne i samme runde. Da kan ikke separate arbeidsdrag og restitusjonsperioder leses ut av rundene. Analysen krever ikke at runden er merket som manuell.

Korte intervaller under 60 sekunder er ikke med. Puls uten hastighet gir bare `MODERATE` restitusjon. `comparable_session_service` har fortsatt en egen hastighetsregel for sammenlignbare økter. Den regelen er ikke endret i denne leveransen.
