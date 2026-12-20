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

## Valgfri temperaturjustert historikk

`GET /api/analysis/personal/segment-hr-history?temperature_adjustment=true` kan vise en separat, retrospektiv temperaturjustering. Standard er `false`, og da er responsen den samme som før. Observerte pulsverdier endres ikke. Justerte verdier beregnes ved forespørsel og lagres ikke.

Referansetemperaturen er `REFERENCE_TEMPERATURE_C = 10`. Den brukes likt for alle måneder og hastigheter, og bare når 10 °C ligger innenfor modellens parede temperaturspenn.

For hver kvalifisert aktivitet er

`adjusted_hr = observed_hr - coefficient_bpm_per_c * (observed_temperature_c - 10)`.

Fortegnet til koeffisienten beholdes. Verdien avrundes ikke før visning. Justeringen skjer per aktivitet før månedlig median. Den månedlige medianpulsen korrigeres ikke med månedens mediantemperatur.

Automatisk justering krever dokumentert `EXTERNAL_WEATHER`, modellkvalitet `MODERATE` eller `GOOD`, minst 10 aktivitetspar, bootstrap-intervall som ikke inneholder null, stabil positiv eller negativ sammenheng, tilstrekkelig temperaturspenn og ingen `SENSITIVITY_UNSTABLE`. `FIT_RECORDED`, `UNKNOWN` og `MISSING` brukes ikke. `LARGE_SOURCE_DIFFERENCE` holdes utenfor. Observasjonens temperatur må ligge innenfor modellens parede område, og avstanden til 10 °C må være dekket av den største parede temperaturforskjellen.

Absolutt justering over `MAX_ABS_ADJUSTMENT_BPM = 8` klippes ikke. Observasjonen utelates med `CORRECTION_OUT_OF_RANGE`. Grensen er en operativ heuristikk.

Før justert kurve tillates, deles aktivitetene kronologisk. Omtrent de første 70 prosentene er kandidater til trening, men skillet legges på en kalenderdag. Alle aktiviteter før den dagen brukes til å estimere koeffisienten. Aktiviteter på og etter skillet er hold-out. Ingen aktivitet er i begge deler, og senere aktiviteter brukes ikke til å estimere modellen som testes. Minst 5 treningspar og 5 valideringspar kreves. På hold-out-parene sammenlignes median absolutt pulsforskjell før justering med median absolutt pulsforskjell etter at begge aktivitetene er justert med treningskoeffisienten. Forbedring krever at feilen etter justering er lavere. Ellers er status `VALIDATION_NO_IMPROVEMENT` eller `VALIDATION_INSUFFICIENT_DATA`, og justert kurve vises ikke.

Når valideringen er bestått, brukes én felles modell estimert frem til referansedagen. Historiske justerte punkter er retrospektiv modelljustering, ikke prognoser som var tilgjengelige den gangen.

Et månedspunkt vises bare med minst 3 justerte aktiviteter og minst 60 prosent dekning. `matched_observed_median_hr` bruker de samme aktivitetene som den justerte medianen. Ved lavere dekning er justert median null.

Justering avvises blant annet ved for få par, udokumentert temperaturkilde, modellkvalitet under `MODERATE`, bootstrap-intervall som inneholder null, uklar retning, for lite temperaturspenn, ustabil sensitivitetsanalyse, referansetemperatur utenfor modellgrunnlaget, temperatur utenfor modellens parede område, temperaturavstand som de parede parene ikke dekker, justering over 8 slag, utilstrekkelig månedsdekning og manglende forbedring på hold-out-data. Modellvinduet er 24 måneder frem til dagen før referansedagen. Måneder utenfor det vinduet kan fortsatt vise observert puls, men ikke justert puls.

Temperaturjusteringen korrigerer ikke stigning. Kombinert temperatur- og stigningsjustering er en egen visning, beskrevet i `docs/COMBINED_HR_ADJUSTMENT.md`.
