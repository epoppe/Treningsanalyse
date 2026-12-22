# Hvilepuls og løpsfart ved samme puls

`GET /api/analysis/personal/resting-hr-speed-response` er en individuell og eksplorativ analyse. Den undersøker om avvik fra personlig hvilepuls historisk har falt sammen med høyere eller lavere observert løpsfart ved 150 bpm. Analysen gir ingen medisinsk konklusjon og ingen treningsanbefaling.

## Datakilde

Den lagrede verdien er `RestingHeartRate.resting_heart_rate`. Garmin-klienten henter `restingHeartRate` fra `/wellness-service/wellness/dailyHeartRate/{dato}`. Synken lagrer verdien på den forespurte kalenderdatoen i `measurement_date`.

`measurement_time` og `measurement_quality` skrives ikke av den nåværende synken. `measurement_date` dokumenterer derfor ikke et faktisk måletidspunkt. Analysen antar ikke at registrert hvilepuls er målt om morgenen eller under søvn.

Garmin-klienten merker verdien fra `dailyHeartRate` som `automatic`. Synken lagrer `measurement_method` fra svaret, og bruker `automatic` når feltet mangler i det innkommende svaret. Eldre rader og direkte innsettinger kan likevel mangle metode. En lagret rad uten metode klassifiseres ikke som automatisk i analysen, fordi raden selv ikke dokumenterer kilden. Originale verdier overskrives ikke.

Følgende inngår ikke: hvilepuls på løpsdagen, nærmeste andre dato, og Garmins `lastSevenDaysAvgRestingHeartRate`.

## Tidskobling

D er løpeturens lokale kalenderdato. Lokal dato kommer fra `local_start_date`, ellers fra `local_date_from_utc()` med `ACTIVITY_TIMEZONE`.

Primæranalysen bruker hvilepuls fra D minus 1 kalenderdag. Manglende verdi erstattes ikke med D minus 2 eller nærmeste tilgjengelige dato. Hvilepuls på D brukes ikke.

## Personlig referanse

For en løpetur på dato D er eksponeringen D minus 1. Referansen er de 28 kalenderdagene før eksponeringsdagen, fra D minus 29 til og med D minus 2. Minst 21 gyldige, unike dager kreves. Dager uten trening inngår når gyldig automatisk hvilepuls er registrert. Eksponeringsverdien inngår aldri i sin egen referanse, og senere dager brukes ikke.

- `resting_hr_deviation_bpm = resting_hr_bpm - baseline_median_bpm`

Desimaler beholdes. Prosentvis avvik brukes ikke som egen eksponering. Eksempel: median 48 bpm og registrert hvilepuls 53 bpm gir avvik +5 bpm.

## Kvalitetskrav

Gyldig hvilepuls må være et endelig tall fra og med 30 bpm til og med 120 bpm. Dette er operative plausibilitetsgrenser i analysen, ikke medisinske terskler. Null, negative verdier, NaN og uendelige verdier er ugyldige. Eksplisitt dårlig målekvalitet ekskluderes. Manuelle registreringer og ukjent målemetode holdes utenfor primæranalysen. Flere ulike automatiske verdier samme dato regnes som motstridende.

Løpsfarten kommer fra `load_speed_observations()`. Standardperioden er 12 måneder. Hvilepulshistorikken leses fra minst 29 dager før periodestart. Én lokal kalenderdag bidrar med høyst én løpetur, den første kvalifiserte.

Spearman-korrelasjon mellom hvilepulsavvik i slag og observert fart beregnes bare ved minst 30 observasjoner, minst 60 dagers spenn, interkvartilbredde i avvik på minst 2 bpm og variasjon i løpsfart. Statistisk signifikans beregnes ikke. Negativ korrelasjon betyr at høyere hvilepulsavvik historisk har sammenfalt med lavere løpsfart. Lavere avvik antas ikke alltid å være gunstig.

## Grupper og dekning

- `BELOW_BASELINE`: avvik under −2 bpm
- `NEAR_BASELINE`: avvik fra og med −2 til og med +2 bpm
- `ABOVE_BASELINE`: avvik over +2 bpm

Dette er operative analysegrenser. Medianer vises fra 5 observasjoner, kvartiler fra 8. Gruppene rangeres ikke.

`resting_hr_coverage_pct` er løpeturer med gyldig automatisk hvilepuls foregående lokale kalenderdag, delt på kvalifiserte løpeturer med observert fart ved målpulsen. `analysis_coverage_pct` er gyldige observasjoner delt på kvalifiserte løpedager.

Visningen starter først etter eksplisitt aktivering.

## Begrensninger

Treningsbelastning, søvn, sykdom, temperatur, alkohol og endringer i fysisk form kan påvirke både hvilepuls og løpsprestasjon. Gruppene sammenlignes også for faktisk puls, temperatur og tidsmessig fordeling. Det gjøres ingen matematisk korreksjon. Analysen identifiserer ikke sykdom eller overtrening.
