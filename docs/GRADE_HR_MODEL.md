# Stigning og puls ved standardisert løpsfart

`GET /api/analysis/personal/grade-hr-model` er en skrivebeskyttet, diagnostisk modell. Den beskriver sammenhengen mellom stigning og puls i brukerens egne stabile løpssegmenter ved samme standardiserte hastighet. Den korrigerer ikke puls, historiske grafer eller treningsanbefalinger.

## Formål

Modellen estimerer en individuell koeffisient i slag per minutt per prosentpoeng stigning. Positiv verdi betyr høyere observert puls i segmentet med høyere stigning. Negativ eller nær null sammenheng rapporteres når dataene viser det. Observasjoner fjernes ikke fordi de går mot en forventet fysiologisk retning.

Sammenligningen skjer primært innenfor samme treningsaktivitet. Det reduserer forskjeller i dagsform og økt mellom løpeturer, men isolerer ikke stigningens årsakseffekt.

## Datakilder

Analysen leser lagrede stabile segmenter gjennom `load_stored_segment_rows()`. Den aggregerer ikke segmenter til én observasjon per aktivitet før matchingen. `load_segment_observations()` brukes fortsatt av eksisterende pulsanalyser og beholder grensen på ±1,0 prosentpoeng stigning.

Tjenesten leser ikke FIT-filer, kaller ikke Garmin og skriver ikke til databasen.

`months` kan være 12, 24 eller 36. Standard er 24. Referansedagen og senere lokale aktivitetsdatoer er utenfor. Perioden starter samme dato `months` måneder før referansedagen og slutter dagen før. Aktivitetens lokale dato brukes.

Bare utendørs løping inngår. Segmentene må ha gjeldende algoritmeversjon og parameterhash, gyldig puls og hastighet, kjent høydegrunnlag og tilstrekkelig puls- og hastighetsdekning. Hastighetene er 9–16 km/t med eksisterende toleranse på 0,2 km/t.

Denne diagnostiske analysen bruker det godkjente stigningsområdet på inntil ±1,5 prosentpoeng. Segmenteringsalgoritmens grenser utvides ikke.

## Kvalitetssikring av stigning

Gjennomsnittlig stigning kan være misvisende når terrenget varierer. Et segment med motbakke og påfølgende utforbakke kan ha netto stigning nær null.

Modellen bruker disse operative reglene:

- absolutt forskjell mellom gjennomsnittlig og median stigning over 0,75 prosentpoeng, når median finnes
- `grade_variability` over eksisterende grense 2,0
- `(elevation_gain_m + elevation_loss_m) / distance_m * 100` over 3,0, samme terrengregel som segmenteringen

Manglende valgfrie terrengfelter avviser ikke segmentet alene. Avvisninger telles per første årsak. Den nye middelverdi-mot-median-grensen er en operativ heuristikk. Eksisterende terrenggrenser er ikke strammet inn.

## Matching

Segmenter matches bare innenfor samme `activity_id` og samme standardiserte hastighet. Et par må ha:

- høyst 0,15 km/t forskjell i faktisk fart
- minst 0,5 prosentpoeng forskjell i stigning
- høyst 25 minutter mellom segmentenes midtpunkter
- gyldig høydegrunnlag på begge segmenter

Midtpunktet er gjennomsnittet av `start_offset_seconds` og `end_offset_seconds`.

Rangeringen er deterministisk og bruker ikke puls, pulsdrift eller løpsøkonomi:

1. minst forskjell i hastighet
2. kortest tidsavstand
3. størst forskjell i stigning
4. minst forskjell i varighet
5. lavest terrengvariasjon
6. segmentindeks

Hver aktivitet gir høyst ett representativt par per hastighet og delmodell. Segmenter fra ulike aktiviteter matches ikke. Segmentene grupperes per aktivitet og hastighet før kandidater lages.

## Koeffisient

For hvert valgt par:

- `delta_grade = higher_grade_pct - lower_grade_pct`
- `delta_hr = higher_grade_hr - lower_grade_hr`
- `grade_coefficient = delta_hr / delta_grade`

Hovedestimatet er medianen av de parvise koeffisientene. Koeffisienten tvinges ikke til å være positiv.

## Motbakke og utforbakke

Tre delmodeller beregnes når grunnlaget tillater det:

- samlet lokal koeffisient for alle gyldige par
- motbakke: tilnærmet flatt segment mot segment med positiv stigning
- utforbakke: tilnærmet flatt segment mot segment med negativ stigning

Tilnærmet flatt er −0,2 til +0,2 prosentpoeng. Minimum 0,5 prosentpoeng stigningsforskjell gjelder fortsatt. Fortegnet er det samme i alle delmodeller: høyere stigning minus lavere stigning. Effekten av +1 prosentpoeng antas ikke å være motsatt av −1 prosentpoeng. Separate estimater vises ikke når det er færre enn fem aktiviteter.

## Pulsdrift og rekkefølge

Puls kan øke gjennom løpeturen selv ved uendret fart og stigning. Modellen registrerer andelen par der høyeste stigning kommer først og sist, median tidsavstand og segmentenes midtpunkt i løpeturen. Segmenter fjernes ikke bare fordi pulsen stiger eller faller. Pulsdrift korrigeres ikke matematisk i denne versjonen.

Hvis minst 80 prosent av parene har samme tidsrekkefølge, nedgraderes modellkvaliteten. Sensitivitetsanalysen gjentar matchingen med høyst 15 minutters tidsavstand. Separate koeffisienter for høyeste stigning først og sist rapporteres når hver gruppe har minst fem par. En forskjell på minst 2,0 slag per prosentpoeng regnes som vesentlig.

## Statistikk og kvalitet

For hver hastighet og delmodell rapporteres antall aktiviteter, kvalifiserte segmenter, aktivitetspar, median stigningsforskjell, median pulsforskjell, median hastighetsforskjell, koeffisient, MAD, P25, P75, andel positive koeffisienter, observert stigningsspenn, største parvise stigningsforskjell, representerte måneder, rekkefølge og sensitivitet.

Operative kvalitetsgrenser:

- under 5 aktiviteter: `INSUFFICIENT_DATA`
- 5–9: `LOW`
- 10–19: `MODERATE`
- 20 eller flere: `GOOD`

Kvaliteten nedgraderes ett nivå, og stopper på `LOW` når det finnes minst fem aktiviteter, ved:

- MAD for koeffisienten minst 2,0 slag per prosentpoeng
- observert stigningsspenn under 1,0 prosentpoeng
- minst 80 prosent av parene med samme tidsrekkefølge
- median faktisk hastighetsforskjell minst 0,10 km/t
- vesentlig forskjell mellom rekkefølgeestimatene
- ustabil sensitivitetsanalyse: endring på minst 1,0 slag per prosentpoeng eller fortegnsskifte
- høyst to representerte måneder, eller minst 80 prosent av parene i én måned

Disse tersklene er operative heuristikker, ikke kalibrerte fysiologiske grenser.

## Usikkerhet

Når det finnes minst ti unike aktiviteter, beregnes et 95 prosent bootstrap-intervall for mediankoeffisienten med 1000 gjentak og fast seed `20261221`. Hvert uttrekk sampler aktiviteter med tilbakelegging. Fordi hver aktivitet gir høyst ett par, er dette det samme som resampling på aktivitetsnivå.

Retningen er `POSITIVE_ASSOCIATION` eller `NEGATIVE_ASSOCIATION` bare når intervallet ligger helt over eller helt under null. Hvis intervallet inneholder null, er status `UNCERTAIN_RELATIONSHIP`. Under fem aktiviteter er status `INSUFFICIENT_DATA`. Sammenhengen presenteres ikke som dokumentert årsakseffekt.

Forventet pulsforskjell ved 0,5 og 1,0 prosentpoeng vises bare når kvaliteten er minst `MODERATE`, retningen er stabil, og både observert stigningsspenn og største parvise forskjell dekker spranget. Modellen ekstrapolerer ikke.

## Validering

Aktivitetene deles kronologisk i omtrent 70 prosent trening og 30 prosent validering. Ingen aktivitet inngår i begge grupper. Koeffisienten estimeres bare på treningsdata.

På valideringsparene sammenlignes median absolutt pulsforskjell før og etter at treningskoeffisienten trekkes fra. Nullmodellen korrigerer ikke for stigning. Valideringen krever minst fem treningsaktiviteter og fem valideringsaktiviteter. Status er `VALIDATION_PASSED`, `VALIDATION_NO_IMPROVEMENT` eller `VALIDATION_INSUFFICIENT_DATA`.

Valideringen er diagnostisk. Den endrer ikke den historiske pulsgrafen.

## API

`GET /api/analysis/personal/grade-hr-model?months=24&day=YYYY-MM-DD`

Responsen inneholder modellversjon, analyseperiode, matching-kriterier, tilgjengelige aktiviteter og segmenter, avvisninger per årsak, alle standardiserte hastigheter, samlet koeffisient, motbakke- og utforbakkekoeffisient, usikkerhetsintervaller, sensitivitet, validering, modellkvalitet og begrensninger.

## Begrensninger

Parene er sammenlignbare bare innenfor samme løpetur og de målte kriteriene. Pulsdrift, underlag, vind og dagsform kan fortsatt påvirke resultatet. En diagnostisk koeffisient er ikke en korreksjon, og observerte pulsverdier endres ikke. Felles status for temperatur- og terrengjustering er beskrevet i `docs/PERFORMANCE_ADJUSTMENTS.md`. Lokal stigning til dekning beregnes over 100 m og erstatter ikke den lagrede segmentmodellen. Valgfri kombinert justering av historisk graf er beskrevet i `docs/COMBINED_HR_ADJUSTMENT.md`. Observert stigningsspenn i denne modellen beregnes fra segmentene i de valgte parene.
