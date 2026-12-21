# Nattlig HRV og løpsfart ved samme puls

`GET /api/analysis/personal/hrv-speed-response` er en individuell og eksplorativ analyse. Den undersøker om avvik fra personlig HRV-normalnivå historisk har falt sammen med høyere eller lavere observert løpsfart ved 150 bpm. Analysen gir ingen treningsanbefaling og antar ikke at høyere HRV alltid er bedre.

## HRV-kilde

Den lagrede verdien er `HRV.rmssd`. Synken henter Garmin `lastNightAvg` fra `/hrv-service/hrv/{dato}` og lagrer den på den forespurte kalenderdatoen med `measurement_type=during_sleep`.

Garmin beskriver `CalendarDate` som datoen sammendraget vises på i Garmin Connect, og `LastNightAvg` som gjennomsnittlig HRV fra siste natt. Detaljerte Garmin-svar viser at natten som hører til en kalenderdato, slutter samme morgen. Analysen bruker denne dokumenterte betydningen.

`upsert_hrv_to_db()` setter `measurement_time` til midnatt UTC. Dette er et konstruert tidspunkt og brukes ikke som dokumentasjon på når målingen skjedde.

Følgende inngår ikke: HRV fra treningsaktiviteter, manuelle morgenmålinger, ukentlig gjennomsnitt, høyeste femminutters HRV og Garmin HRV-status.

## Datokobling

Løpeturen kobles først med samme søvnregel som `docs/SLEEP_SPEED_RESPONSE.md`: siste avsluttede søvn med dokumentert oppvåkning før aktivitetsstart, høyst 24 timer tidligere.

HRV-datoen må være den lokale kalenderdatoen for den oppvåkningen. Hvis søvnkoblingen mangler, eller HRV bare finnes på en annen dato, registreres `UNCERTAIN_DATE_MATCH` og observasjonen holdes utenfor primæranalysen. Datoforskyvning velges ikke ut fra hvilken som gir sterkest korrelasjon.

## Personlig referanse

For hver natt brukes de foregående 28 kalenderdagene. For 29. desember er referansen 1.–28. desember. Den aktuelle natten inngår aldri i sin egen referanse, og senere netter inngår ikke.

Referansen bruker alle gyldige nattlige målinger i vinduet, også netter før dager uten løping. Minst 21 gyldige, unike netter kreves.

- `hrv_deviation_ms = nightly_hrv_ms - baseline_median_ms`
- `hrv_deviation_pct = 100 * (nightly_hrv_ms - baseline_median_ms) / baseline_median_ms`

Eksisterende beregninger, som 28-dagers median i `ppap_metrics_service.py` og Garmin-baseline i readiness, endres ikke. Garmin sine lagrede baseline-verdier overskrives ikke og brukes ikke som erstatning for manglende HRV.

## Kvalitetskrav

Gyldig nattlig HRV må være et endelig tall fra og med 5 ms til og med 250 ms. Null, negative verdier, NaN og uendelige verdier er ugyldige. Eksplisitt dårlig målekvalitet ekskluderes. Manglende måletype regnes som ukjent kilde. Flere ulike verdier samme natt regnes som motstridende. Originale rader skrives ikke om.

Løpsfarten kommer fra `load_speed_observations()`. Standardperioden er 12 måneder. HRV-historikken leses fra minst 28 dager før periodestart. Én natt bidrar med høyst én løpetur, den første kvalifiserte.

Spearman-korrelasjon mellom HRV-avvik i prosent og observert fart beregnes bare ved minst 30 observasjoner, minst 60 dagers spenn, interkvartilbredde i avvik på minst 5 prosentpoeng og variasjon i løpsfart. Statistisk signifikans beregnes ikke.

## Grupper og dekning

- `BELOW_BASELINE`: avvik under −10 %
- `NEAR_BASELINE`: avvik fra og med −10 % til og med +10 %
- `ABOVE_BASELINE`: avvik over +10 %

Dette er operative analysegrenser. Medianer vises fra 5 observasjoner, kvartiler fra 8. Gruppene rangeres ikke.

`hrv_coverage_pct` er løpeturer med dokumentert nattlig HRV delt på kvalifiserte løpeturer med observert fart ved målpulsen. `baseline_coverage_pct` er netter med tilstrekkelig referansehistorikk delt på valgte netter etter regelen om én løpetur per natt.

## Begrensninger

Treningsbelastning, sykdom, søvn, temperatur og endringer i fysisk form kan påvirke både HRV og løpsprestasjon. Det gjøres ingen matematisk korreksjon. Analysen trekker ingen medisinske konklusjoner.
