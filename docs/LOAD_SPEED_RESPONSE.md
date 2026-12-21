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

## Begrensninger

Resultatet kan påvirkes av langsiktig formutvikling, sesongvariasjon, temperatur og terreng, tidligere treningsbelastning, restitusjon, sykdom og skade, endret sammensetning av treningen, begrenset antall observasjoner og trening i referanse- og oppfølgingsperiodene. Disse forholdene korrigeres ikke statistisk i denne analysen.
