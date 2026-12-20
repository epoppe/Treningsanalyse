# Temperatur og puls ved standardisert løpsfart

`GET /api/analysis/personal/temperature-hr-model` er en skrivebeskyttet, diagnostisk modell. Den beskriver sammenhengen mellom registrert temperatur og puls i brukerens egne stabile løpssegmenter. Den korrigerer ikke puls, historiske grafer eller treningsanbefalinger.

## Formål

Modellen estimerer en individuell koeffisient i slag per minutt per grad Celsius. Positiv verdi betyr høyere observert puls i den varmere aktiviteten i sammenlignbare par. Negativ eller nær null sammenheng rapporteres når dataene viser det. Observasjoner fjernes ikke fordi de går mot en forventet retning.

## Datakilder

Analysen leser samme lagrede segmentobservasjoner som puls-sammenligningen ved standardisert fart, gjennom `load_segment_observations()`. Den leser ikke FIT-filer, kaller ikke Garmin og henter ikke vær.

Hver aktivitet gir én observasjon per hastighet fra 9 til 16 km/t. Referansedagen og senere lokale aktivitetsdatoer er utenfor. `months` kan være 12, 24 eller 36. Standard er 24. Perioden starter samme dato `months` måneder før referansedagen og slutter dagen før.

Temperatur vurderes med `assess_temperature()`. Bare gyldige temperaturer inngår. `MISSING`, `UNKNOWN` og observasjoner med `LARGE_SOURCE_DIFFERENCE` holdes utenfor. Kilder blandes ikke i samme modell.

`EXTERNAL_WEATHER` er lufttemperatur fra Frost eller MET når værkilden er lagret. Den velges når den gir minst fem par. Ellers kan `FIT_RECORDED` brukes som eksplorativ modell. FIT-resultatet beskrives som sammenheng med registrert FIT-temperatur, ikke som sikker sammenheng med utetemperatur.

## Matching

Et par må ha:

- samme standardiserte hastighet
- høyst 0,15 km/t forskjell i faktisk fart
- høyst 0,3 prosentpoeng forskjell i gjennomsnittlig stigning
- høyst 42 dagers tidsavstand
- minst 5 °C temperaturforskjell
- samme temperaturkilde

Puls, pulsdrift og løpsøkonomi brukes ikke til å velge par. Forskjell i segmentvarighet inngår bare som siste rangeringsledd etter tidsavstand.

Matchingen er generell, ikke todelt mellom to perioder. Samme aktivitet kan være den varmere i ett mulig par og den kaldere i et annet, men den brukes høyst én gang i hastighetsmodellen. Algoritmen maksimerer først antall par. Deretter reduseres samlet fartsforskjell, stigningsforskjell, tidsavstand og varighetsforskjell. En paret aktivitet kan byttes mot en uparet aktivitet når antallet par er uendret og kostnaden blir lavere. Ingen nye eksterne avhengigheter brukes.

## Statistikk

For hvert par er den kaldeste og den varmeste aktiviteten identifisert.

- `delta_temperature = temperature_warm - temperature_cold`
- `delta_hr = heart_rate_warm - heart_rate_cold`
- `temperature_coefficient = delta_hr / delta_temperature`

Primærverdien er medianen av de parvise koeffisientene. Responsen inneholder også antall aktiviteter, antall par, median temperaturforskjell, median pulsforskjell, MAD, 25- og 75-percentil, andel par med positiv sammenheng, laveste og høyeste temperatur, kilde, måneder og år.

Forventet pulsforskjell ved 5 °C og 10 °C vises bare når kvaliteten er minst `MODERATE`, retningen er stabil, og den observerte temperaturforskjellen dekker det aktuelle spranget. Modellen ekstrapolerer ikke utenfor observert temperaturspenn.

## Usikkerhet

Foreløpige grenser: under 5 par `INSUFFICIENT_DATA`, 5–9 `LOW`, 10–19 `MODERATE`, 20 eller flere `GOOD`.

Kvaliteten nedgraderes ett nivå per forhold, og stopper på `LOW` når det finnes minst fem par. De operative grensene er MAD for koeffisienten minst 0,40 slag per °C, temperaturspenn under 8 °C blant de parede aktivitetene, høyst to representerte måneder eller minst 80 prosent av de parede aktivitetene i én årstid, andel par der den varmeste aktiviteten kom sist på minst 0,80 eller høyst 0,20, FIT-kilde, og vesentlig endring i sensitivitetsanalysen. Uparede aktiviteter utvider ikke dette spennet.

Når det finnes minst ti par, beregnes et bootstrap-intervall for mediankoeffisienten med 1000 gjentak og fast seed `20261220`. Hvert uttrekk sampler hele par med tilbakelegging. Intervallet er betinget på de valgte parene og matchingen. Det er ikke et mål på fysiologisk årsakssikkerhet.

Retningen er `POSITIVE_ASSOCIATION` eller `NEGATIVE_ASSOCIATION` bare når intervallet ligger helt over eller helt under null. Hvis intervallet inneholder null, er status `UNCERTAIN_RELATIONSHIP`. Det betyr ikke at temperatur er uten betydning.

## Sesong og treningsutvikling

For hvert par registreres om den varmeste aktiviteten kom sist. Responsen viser denne andelen, median tidsavstand, representerte måneder og år, og fordeling mellom årstider.

Sensitivitetsanalysen gjentar matchingen med høyst 21 dagers avstand. Den rapporteres separat når den har minst fem par. Hvis koeffisienten da endrer seg med minst 0,30 slag per °C, eller skifter fortegn, markeres `SENSITIVITY_UNSTABLE`.

Mulig skjevhet markeres når nesten alle varme aktiviteter ligger sist, når observasjonene ligger i en kort sesong, når temperaturspennet er lite, eller når kortere tidsavstand endrer resultatet vesentlig. Modellen påstår ikke at temperaturens årsakseffekt er isolert.

## Begrensninger

Parene er sammenlignbare bare på de målte kriteriene. Dagsform, underlag, vind, søvn og treningsbelastning kan fortsatt påvirke pulsen. En diagnostisk koeffisient er ikke en korreksjon, og den skal ikke brukes som om pulsen allerede er justert.

Senere temperaturkorreksjon krever minst en stabil retning, tilstrekkelig temperaturspenn, dokumentert temperaturkilde og en egen beslutning om at korreksjonen ikke skal skjule treningsutvikling. Denne oppgaven innfører ingen slik korreksjon og lagrer ingen modell.
