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

## Begrensninger

Resultatet kan påvirkes av langsiktig formutvikling, sesongvariasjon, temperatur og terreng, tidligere treningsbelastning, restitusjon, sykdom og skade, endret sammensetning av treningen, begrenset antall observasjoner og trening i referanse- og oppfølgingsperiodene. Disse forholdene korrigeres ikke statistisk i denne analysen.
