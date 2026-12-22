# Belastning og fart ved samme puls

Fanen Personlig på `/analyse` viser denne analysen sammen med terskel-, VO2- og rolig-volumanalysene. Visningen endrer ikke beregningene. Samlet treningsbelastning bruker ikke manuelle øktvurderinger eller FIT-reservekilde. Detaljvisningen kan vise de gyldige blokkene som punkter med `average_weekly_tss` mot `speed_change_pct`.

`GET /api/analysis/personal/load-speed-response` er en skrivebeskyttet, eksplorativ analyse av sammenhengen mellom gjennomsnittlig ukentlig treningsbelastning og senere endring i observert løpsfart ved konstant puls. Den skriver ingenting, leser ikke FIT-filer og kaller ikke Garmin. Den endrer ikke TSS-beregningen, coaching, readiness eller rangeringen av treningsresponser.

## Parametere

- `target_hr_bpm` er 120, 130, 140, 150, 160 eller 170. Standard er 150.
- `months` er 3, 6, 12, 24 eller 36. Standard er 36.
- `as_of_date` er referansedagen. `day` godtas som samme dato, i tråd med de andre personlige analysene.

Pulstoleransen er den eksisterende `HR_TOLERANCE_BPM = 2`. Farten hentes med `load_speed_observations()` og er utelukkende observert hastighet. Hver aktivitet teller én gang, uavhengig av antall segmenter.

## Blokker

Siste komplette kalenderdag er dagen før referansedagen. Historikken går `months` måneder tilbake fra referansedagen. Blokkene forankres bakover fra siste komplette dag og overlapper ikke.

Hver komplett blokk er 70 dager:

- referanse: 21 dager
- belastning: 28 dager
- oppfølging: 21 dager

Aktiviteter på referansedagen og senere inngår ikke. En aktivitet kan bare ligge i én blokk.

## Belastning

Belastningsperioden leses med `TrainingStressService.daily_load()`.

- `total_tss` er summen av døgn-TSS når alle 28 dagene har kjent belastning.
- `average_weekly_tss` er `total_tss / 4`.
- `training_days` er dager med `coverage_status=activity`.
- `rest_days` er bekreftede hviledager. De har TSS 0.
- `load_coverage_pct` er andelen dager med kjent belastning.

`unknown` og `incomplete` har ukjent belastning. Slike dager settes ikke til null. Blokker med ufullstendig belastningsgrunnlag tas ikke med i sammenhengsanalysen.

## Prestasjonsendring

For referanse og oppfølging beregnes median fart, median faktisk puls og antall aktiviteter.

- `speed_change_kmh` er fart etter minus fart før.
- `speed_change_pct` er positiv når farten er høyere ved samme målpuls.
- `pace_change_seconds_per_km` er tempo etter minus tempo før. Negativ verdi betyr raskere tempo.

En blokk er gyldig bare når belastningen er komplett og den eksisterende periodesammenligningen i fart-ved-puls er sammenlignbar. Det krever minst tre aktiviteter i hver periode og høyst 1,5 slag forskjell i faktisk medianpuls. Temperatur, stigning, segmentplassering, pulsdrift og spredning vurderes med de samme reglene. Manglende temperatur nedgraderer kvaliteten slik den eksisterende sammenligningen gjør, og ekskluderer ikke blokken alene når sammenligningen fortsatt er gyldig.

## Sammenheng

Spearman-rangkorrelasjon beregnes mellom gjennomsnittlig ukentlig TSS og prosentvis fartsendring når det finnes minst 8 gyldige blokker, minst 3 ulike belastningsnivåer og variasjon i fartsendringen. Like verdier får gjennomsnittlig rang.

Ved utilstrekkelig grunnlag er korrelasjonsstatus `INSUFFICIENT_DATA`. Blokker og dekning returneres likevel.

Sensitiviteten beregnes ved å fjerne én gyldig blokk om gangen. Sammenhengen er ustabil når fortegnet endres, eller når en slik ny beregning ikke kan gjøres.

Korrelasjonen er ikke en dokumentert treningseffekt. Analysen finner ikke optimal treningsbelastning og gir ingen treningsanbefaling.

## Dose-respons for ukentlig TSS

Samme svar inneholder `dose_response`. Den bruker de allerede beregnede gyldige blokkene og gjør ingen nye databaseoppslag. Eksponeringen er `average_weekly_tss`, og responsen er `speed_change_pct`. Analyseperioder, aktivitetsutvalg, kvalitetskrav, TSS, puls og prestasjonsendring er de samme som i korrelasjonen. Spearman-korrelasjonen beregnes uendret.

Dette er en annen analyse enn `analyze_dose_response()` i `training_response_service.py`. Den eldre funksjonen bruker glidende ukesvinduer, residualiserte utfall, tertilgrenser som kan splitte like verdier, og kan returnere `best_supported_historical_range`. Den nye analysen bruker ferdige 70-dagersblokker, observerte prosentvise fartsendringer og personlige TSS-tertiler. Den velger ikke et beste belastningsområde og endrer ikke den eldre dose-responsen.

### Gruppering

Gyldige blokker med endelig `average_weekly_tss` som er minst 0, og endelig `speed_change_pct`, kan inngå. TSS lik 0 beholdes når blokken allerede er godkjent. `None`, NaN, uendelig og negativ TSS tas ikke med. Samme blokk telles én gang.

Blokkene sorteres etter TSS og deretter blokkidentitet. Like TSS-verdier holdes i samme gruppe. Grensene legges bare mellom ulike observerte TSS-verdier. Blant inndelinger der hver av gruppene `LOWER_LOAD`, `MIDDLE_LOAD` og `HIGHER_LOAD` har minst 3 blokker, velges den med minst forskjell mellom største og minste gruppe. Ved likhet velges inndelingen nærmest like store grupper, deretter laveste første grense og laveste andre grense. Prestasjonsendringen brukes ikke til å velge grenser. Det brukes ingen universelle TSS-grenser.

Operative minimumskrav er navngitte konstanter: minst 9 gyldige blokker, minst 3 blokker per gruppe og minst 3 ulike belastningsverdier. Dersom tre forsvarlige grupper ikke kan lages, er status `INSUFFICIENT_DATA`. Kvalitetskravene senkes ikke.

### Resultat per gruppe

Hver gruppe returnerer antall blokker, minste, største og median ukentlig TSS, median, gjennomsnitt, kvartiler, minste og største fartsendring, antall perioder med fremgang, uendret fart og tilbakegang, andel perioder med fremgang og blokkidentiteter. Median fartsendring er det primære resultatet.

- fremgang: `speed_change_pct > 0`
- uendret: `speed_change_pct == 0`
- tilbakegang: `speed_change_pct < 0`

Beregningene bruker uavrundede verdier. Kvartilene `q1` og `q3` bruker samme lineære interpolasjon som segmenthistorikken, med rang `(n-1)*p`. Forskjellen mellom gruppenes medianer oppgis i prosentpoeng. Positiv endring er ikke automatisk praktisk eller statistisk betydningsfull fremgang.

### Sensitivitet og kvalitet

Innenfor hver gruppe fjernes én blokk om gangen, med uendrede gruppegrenser. Svaret inneholder laveste og høyeste leave-one-out-median og om fortegnet er det samme som i den opprinnelige medianen. Null behandles som eget fortegn. Dette er en følsomhetsanalyse, ikke et statistisk konfidensintervall.

Ekskluderende årsaker er `INSUFFICIENT_BLOCKS`, `INSUFFICIENT_DISTINCT_LOAD_LEVELS` og `INSUFFICIENT_BLOCKS_PER_GROUP`. Informative flagg er `LIMITED_LOAD_VARIATION`, `SMALL_GROUP_SIZE` og `UNSTABLE_GROUP_MEDIAN`. Variasjonen regnes som svært begrenset når `(høyeste TSS − laveste TSS)` delt på median TSS er under 0,15. Når medianen er 0, brukes høyeste TSS som nevner. En gruppe med nøyaktig 3 blokker gir `SMALL_GROUP_SIZE`.

Detaljvisningen for samlet treningsbelastning viser gruppene under det eksisterende spredningsdiagrammet. Visningen beregner ikke dose-responsen på nytt og markerer ingen gruppe som optimal.

### Utbytte ved økende belastning

`dose_response.marginal_response` beskriver forskjellen mellom de samme tre gruppene. Gruppegrenser, gruppetilhørighet og medianer endres ikke.

Belastningsforskjellen bruker gruppenes faktiske `median_weekly_tss`:

- `lower_to_middle_tss_delta` er middels median minus lavere median.
- `middle_to_higher_tss_delta` er høyere median minus middels median.

Avstanden antas ikke å være lik, og midtpunktet mellom minste og største TSS brukes ikke.

Fremgangen normaliseres med de eksisterende prosentpoengforskjellene:

- `lower_to_middle_pp_per_100_tss` er `middle_minus_lower_pp / lower_to_middle_tss_delta * 100`.
- `middle_to_higher_pp_per_100_tss` er `higher_minus_middle_pp / middle_to_higher_tss_delta * 100`.
- `slope_change_pp_per_100_tss` er det andre stigningstallet minus det første.

Stigningstallene er deskriptive. De er ikke en forventet effekt av å øke treningen med 100 TSS, og de ekstrapoleres ikke utenfor de observerte nivåene.

Beregningen krever gyldig dose-respons, tre grupper, endelige medianer og strengt stigende median-TSS. Tilgrensende medianer må dessuten være minst `MARGINAL_MIN_MEDIAN_SEPARATION_FRACTION = 0,05` av medianbelastningen i `MIDDLE_LOAD` fra hverandre. Ellers er status `INSUFFICIENT_DATA` med `INSUFFICIENT_TSS_SEPARATION`. `None`, NaN, uendelig og null i nevneren gir ikke stigningstall. Dose-respons-tabellen beholdes likevel.

Mønsteret klassifiseres slik, i denne rekkefølgen:

1. Hvis første stigningstall er høyst 0,25: `NO_CLEAR_PATTERN`. Negativ eller nær null første stigning tolkes ikke som avtakende utbytte.
2. Hvis første er større enn 0,25 og andre er mindre enn −0,25: `POSSIBLE_REVERSAL`.
3. Hvis første er større enn 0,25 og andre har absoluttverdi høyst 0,25: `POSSIBLE_PLATEAU`.
4. Hvis begge er større enn 0,25 og andre er høyst halvparten av første: `POSSIBLE_DIMINISHING_RETURNS`.
5. Hvis begge er større enn 0,25: `CONTINUED_POSITIVE_ASSOCIATION`.
6. Ellers `NO_CLEAR_PATTERN`.

Nær null betyr absolutt stigningstall høyst `MARGINAL_NEAR_ZERO_PP_PER_100_TSS = 0,25` prosentpoeng per 100 TSS. Tydelig positiv eller negativ betyr absoluttverdi større enn 0,25. Dette er diagnostiske heuristikker, ikke kalibrerte grenser.

Sensitiviteten fjerner én gyldig blokk om gangen og beholder opprinnelig gruppetilhørighet. En gruppe som opprinnelig hadde tre blokker kan midlertidig ha to, styrt av `MARGINAL_LOO_MINIMUM_GROUP_SIZE = 2`. Det senker ikke minimumskravet for selve dose-responsen. En iterasjon er ugyldig når stigningstallene ikke kan beregnes. `same_pattern_pct` bruker antall gyldige iterasjoner som nevner. Stabilitet klassifiseres bare når minst `MARGINAL_MIN_VALID_ITERATION_FRACTION = 0,80` av iterasjonene er gyldige: `STABLE` fra `MARGINAL_STABLE_PATTERN_PCT = 80`, `MODERATE` fra `MARGINAL_MODERATE_PATTERN_PCT = 60`, ellers `UNSTABLE`. For få gyldige iterasjoner gir `INSUFFICIENT_DATA` og `INCOMPLETE_SENSITIVITY_ANALYSIS`. Dette er ikke en sannsynlighet eller et konfidensintervall.

`interpretation_available` er sann bare når mønsteret kan beregnes, `LIMITED_LOAD_VARIATION` ikke er satt, og stabiliteten er `STABLE` eller `MODERATE`. Ved ustabilitet eller begrenset grunnlag vises usikkerheten foran mønstertolkningen.

Analysen er observasjonell. Tre gruppemedianer sier lite om formen på en hel dose-respons-kurve. Enkeltperioder, årstid, tidligere form, treningsinnhold, sykdom, skade, søvn og restitusjon kan påvirke resultatet. Gruppene bygger på brukerens egen historikk. Det trekkes ingen kausal eller fysiologisk konklusjon, og analysen gir ingen treningsanbefaling.

## Historisk underbygde belastningsområder

Samme svar inneholder `individual_load_ranges`. Analysen er en ren funksjon over de allerede godkjente blokkene, den eksisterende `dose_response` og analyseperioden. Den gjør ingen nye databaseoppslag, leser ikke FIT-filer og endrer ikke korrelasjon, dose-respons, marginal dose-respons eller `best_supported_historical_range` i `training_response_service.py`.

Formålet er å undersøke innen hvilke observerte områder for gjennomsnittlig ukentlig TSS brukeren gjentatte ganger har hatt positiv utvikling i løpsfart ved samme puls. Et slikt område er ikke nødvendigvis optimalt, trygt eller anbefalt. Analysen lager ingen treningsresept.

### Datagrunnlag og grupper

Bare gyldige blokker fra belastningsanalysen brukes: 21 dager referanse, 28 dager belastning og 21 dager oppfølging. `average_weekly_tss` kommer fra en komplett belastningsperiode, og utfallet er `speed_change_pct`. Ukjent dagsbelastning erstattes ikke med 0. Det lages ingen nye analysevinduer.

Gruppene `LOWER_LOAD`, `MIDDLE_LOAD` og `HIGHER_LOAD` gjenbrukes fra `dose_response.groups`. Tilknytningen følger `block_ids` og den kanoniske blokkidentiteten. Dupliserte eller ukjente identiteter teller ikke som ekstra evidens. Grensene beregnes ikke på nytt ut fra prestasjon. For hver gruppe vises de faktisk observerte minste og største TSS-verdiene. Verdiene mellom dem er ikke dermed testet.

### Tidlig og sen periode

Hele analyseperioden deles ved sitt kronologiske midtpunkt før utfall vurderes. En blokk hører til tidlig halvdel når belastningsperiodens sluttdato er på eller før midtpunktet, ellers til sen halvdel. Gruppegrensene er de samme i begge halvdeler. For hver gruppe og halvdel oppgis antall gyldige blokker, første og siste belastningsdato, median prosentvis fartsendring og antall med positiv, null og negativ utvikling.

Dette er en retrospektiv konsistenskontroll. Det er ikke uavhengig prediktiv validering.

### Evidenskrav

En gruppe kan bare få status `REPEATED_POSITIVE_HISTORY` når alle disse konservative diagnostiske kravene er oppfylt:

- eksisterende dose-respons har status `VALID`
- minst `RANGE_MINIMUM_GROUP_BLOCKS = 4` forskjellige gyldige blokker i gruppen
- minst `RANGE_MINIMUM_HALF_BLOCKS = 2` blokker i hver kronologisk halvdel
- positiv median fartsendring i begge halvdeler
- strengt positiv median for hele gruppen
- mer enn halvparten av blokkene har positiv fartsendring
- eksisterende leave-one-out minimumsmedian er strengt positiv
- ingen flagg for utilstrekkelig eller svært begrenset TSS-variasjon

Tersklene er ikke medisinske eller statistisk kalibrerte grenser, og de optimaliseres ikke.

`NO_CLEAR_REPEATED_POSITIVE_HISTORY` betyr at tidsdekningen er tilstrekkelig, men at resultatene ikke er konsistente. `INSUFFICIENT_DATA` betyr for få blokker, for lite variasjon eller manglende tidsdekning. Manglende eller usikker evidens klassifiseres ikke som negativ effekt. Manglende HRV, søvn eller hvilepuls brukes ikke som dokumentasjon på negativ belastningseffekt.

Alle grupper som oppfyller kravene returneres separat. Gruppene slås ikke sammen til ett intervall. Hvis ingen gruppe kvalifiserer, er `qualified_range_ids` tom. Analysen velger ikke gruppen med høyest median. Marginal stigning, HRV, søvnavvik og hvilepuls brukes ikke som vekter.

Dekningen av restitusjonsgrunnlaget vurderes separat i `docs/RECOVERY_ANALYSIS_COVERAGE.md`. Den oversikten er kontekst for hvor mye restitusjonsdata som finnes, og korrelasjonene der brukes ikke som dokumentasjon på effekt i en bestemt TSS-gruppe.

Detaljvisningen har underseksjonen «Historisk underbygde belastningsområder». Statusen «Gjentatt historisk fremgang» vises bare når alle kravene er oppfylt. Ved manglende grunnlag står det at datagrunnlaget foreløpig ikke er tilstrekkelig til å identifisere et belastningsområde med gjentatt historisk fremgang.

## Begrensninger

Resultatet kan påvirkes av langsiktig formutvikling, sesongvariasjon, temperatur og terreng, tidligere treningsbelastning, restitusjon, sykdom og skade, endret sammensetning av treningen, begrenset antall observasjoner og trening i referanse- og oppfølgingsperiodene. Disse forholdene korrigeres ikke statistisk i denne analysen.
