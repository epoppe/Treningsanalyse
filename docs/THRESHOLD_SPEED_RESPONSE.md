# Terskeløkter og fart ved samme puls

`GET /api/analysis/personal/threshold-speed-response` er en skrivebeskyttet, eksplorativ analyse av sammenhengen mellom antall terskeløkter og senere endring i observert løpsfart ved konstant puls. Den bygger på `docs/LOAD_SPEED_RESPONSE.md` og bruker de samme analyseblokkene, den samme målpulsen og den samme prestasjonsendringen. Den skriver ingenting og kaller ikke Garmin. Detaljvisningen kan vise de gyldige blokkene som punkter med `threshold_session_count` mot `speed_change_pct`.

## Parametere

Samme parametere som load-speed-response:

- `target_hr_bpm`: 120, 130, 140, 150, 160 eller 170. Standard 150.
- `months`: 3, 6, 12, 24 eller 36. Standard 36.
- `as_of_date`: referansedag. Historikken slutter dagen før.
- `use_fit_interval_fallback`: standard `false`. Se `docs/FIT_INTERVAL_FALLBACK.md`.
- `use_manual_session_reviews`: standard `false`. Når den er `true`, telles effektiv økttype etter manuell vurdering. Parameteren er uavhengig av FIT-reservekilden. Se `docs/SESSION_TYPE_REVIEW.md`.

## Analyseblokker

Blokkene hentes fra `load_speed_response`. Hver komplett blokk er 70 dager, forankret bakover fra siste komplette kalenderdag:

- 21 dager referanse
- 28 dager belastning
- 21 dager oppfølging

Fart før og etter, prosentvis fartsendring og kvalitetskrav er de samme som i belastningsanalysen. En blokk kan bare inngå i terskelanalysen dersom den allerede er godkjent der.

## Terskeløkter

Løpeaktiviteter i belastningsperioden klassifiseres med `SessionClassifierService`. Bare `session_type == "threshold"` telles. Tempo, VO2-intervaller, anaerobe økter, blandede økter og konkurranser telles ikke.

Felles lasting og historisk klassifisering ligger i `classified_session_basis`. LT1 og LT2 hentes fra siste terskelobservasjon der den lokale observasjonsdatoen er på eller før aktivitetsdatoen. `observed_at` lagres i UTC, så en observasjon etter midnatt lokal tid hører til neste lokale dag. Terskelhistorikk etter aktivitetsdatoen brukes ikke. Dersom ingen slik observasjon finnes, er klassifiseringen usikker og blokken tas ikke med som dokumentert grunnlag. Denne analysen endrer ikke TSS eller prestasjonsmålet. Intervallstruktur og arbeidsintensitet i klassifisereren er beskrevet i `docs/INTERVAL_STRUCTURE.md`. Terskellignende intervaller kan nå telles som `threshold` i stedet for `vo2_intervals`. Det er en klassifiseringsendring, ikke en ny måling av terskeltid.

En aktivitet telles høyst én gang. En terskeløkt med flere intervaller er én økt. `total_running_duration_minutes` er samlet løpstid, ikke tid ved terskelintensitet. Oppvarming, pauser og nedjogging presenteres ikke som terskeltid.

## Kvalitet

I tillegg til godkjenning fra load-speed-response kreves:

- minst én relevant løpeaktivitet
- minst 80 prosent klassifiseringsdekning blant disse løpeaktivitetene
- dokumenterbar historisk klassifisering

Konstantene er `MIN_CLASSIFICATION_COVERAGE_PCT`, `MIN_RUNNING_ACTIVITIES` og `MIN_THRESHOLD_LEVELS`.

Ekskludering skiller mellom ingen løpeaktiviteter, manglende klassifisering, utilstrekkelig klassifiseringsdekning og udokumentert historisk klassifisering. Null terskeløkter med full klassifisering betyr observert fravær i perioden. Manglende klassifisering betyr ikke det samme.

## Sammenheng

Spearman-rangkorrelasjon beregnes mellom `threshold_session_count` og `speed_change_pct` med samme implementasjon som belastningsanalysen. Det kreves minst 8 gyldige blokker, minst 3 ulike antall terskeløkter og variasjon i fartsendringen. Leave-one-out rapporterer minste og største rho og om retningen er stabil.

Samme gyldige blokker brukes til å beregne Spearman-korrelasjon mellom antall terskeløkter og gjennomsnittlig ukentlig TSS. Når absolutt korrelasjon er minst 0,7, settes `HIGH_LOAD_CONFOUNDING_RISK`. Dette er en diagnostisk heuristikk. Perioder med flere terskeløkter kan også ha høyere samlet belastning. En svak korrelasjon med TSS dokumenterer ikke en uavhengig terskeleffekt. Det gjøres ingen multivariat korreksjon.

Ved utilstrekkelig grunnlag er status `INSUFFICIENT_DATA`, og observerte blokker returneres likevel.

## Dose-respons for terskelfrekvens

Samme svar inneholder `dose_response`. Den bruker de allerede beregnede gyldige terskelblokkene og gjør ingen nye databaseoppslag, ingen ny klassifisering og ingen ny lesing av FIT-data. Eksponeringen er `threshold_session_count`, og responsen er `speed_change_pct`. `average_weekly_tss` vises som supplerende belastning. Analyseperioder, historiske terskler, kvalitetskrav, aktivitetsutvalg og prestasjonsendring er de samme som i korrelasjonen. Spearman-korrelasjonen beregnes uendret, og korrelasjonsstatus styrer ikke om gruppene kan vises.

`use_fit_interval_fallback` og `use_manual_session_reviews` påvirker dose-responsen bare gjennom det antallet terskeløkter som allerede er beregnet for det valgte analysegrunnlaget. Gruppegrensene er de samme for målpuls, historikk, FIT-innstilling og manuelle vurderinger.

### Gruppering

Antall terskeløkter er diskret. Tertilinndelingen fra TSS-analysen brukes ikke. Gyldige blokker med `threshold_valid == True`, helt ikke-negativt øktantall, endelig `speed_change_pct` og endelig ikke-negativ `average_weekly_tss` kan inngå. Samme blokk telles én gang.

Faste grupper for antall terskeløkter per 28 dager:

- `ZERO`: 0
- `ONE_TO_TWO`: 1–2
- `THREE_TO_FOUR`: 3–4
- `FIVE_TO_SIX`: 5–6
- `SEVEN_TO_EIGHT`: 7–8
- `NINE_OR_MORE`: 9 eller flere

Grensene er navngitte konstanter. De tilpasses ikke prestasjonsendringen, og grupper slås ikke sammen etter hvilke resultater som gir størst fremgang. Faktisk antall økter er den primære eksponeringsvariabelen. Ukentlig frekvens er median øktantall delt på fire. Samlet varighet av terskeløkter brukes ikke som estimat på tid ved terskel.

### Resultat per gruppe

Hver gruppe returnerer grenser, antall blokker, median øktantall, median ukentlig frekvens, median ukentlig TSS, median, gjennomsnitt, kvartiler, minste og største fartsendring, antall perioder med fremgang, uendret fart og tilbakegang, andel perioder med fremgang, median klassifiseringsdekning, blokkidentiteter, datakvalitet og kvalitetsflagg. Median fartsendring er det primære resultatet.

Datakvalitet:

- `NO_DATA`: ingen blokker
- `SINGLE_OBSERVATION`: én blokk. Den observerte verdien vises, uten beregnet spredning og uten sensitivitet.
- `VERY_LIMITED`: to blokker. Median og antall vises, og gruppen fremheves ikke som robust.
- `LIMITED`: tre eller fire blokker
- `MORE_OBSERVATIONS`: minst fem blokker

Tomme grupper har `block_count = 0` og `null` for udefinerte metrikker. De vises ikke som null prosent fremgang.

Hver gruppe returnerer også `fully_classified_block_count`, `partially_classified_block_count` og `unknown_running_activity_count`. Når `ZERO` har uklassifiserte aktiviteter, settes `ZERO_THRESHOLD_WITH_UNKNOWN_ACTIVITIES`. Formuleringen er «Ingen identifiserte terskeløkter». Manglende klassifisering er ikke dokumentert fravær av terskeltrening.

### Sammenligning, belastning og sensitivitet

Tilgrensende grupper sammenlignes bare når begge har minst 3 gyldige blokker. En tom mellomliggende gruppe hoppes ikke over. Forskjellen i median fartsendring oppgis i prosentpoeng. Analysen rangerer ikke grupper og beregner ikke optimal terskelfrekvens. Avtakende utbytte klassifiseres ikke.

Median ukentlig TSS vises for hver gruppe. Eksisterende `load_confounding` beholdes. Når absolutt Spearman-korrelasjon mellom antall terskeløkter og ukentlig TSS er minst 0,7, vises den eksisterende advarselen. Forskjellen korrigeres ikke statistisk, og terskeltreningen tillegges ikke en selvstendig effekt.

For grupper med minst tre blokker fjernes én blokk om gangen, med uendrede gruppegrenser og opprinnelig gruppetilhørighet. Svaret inneholder laveste og høyeste leave-one-out-median og om fortegnet er stabilt. Dette er en følsomhetsanalyse, ikke et statistisk konfidensintervall.

Samlet status:

- `INSUFFICIENT_DATA`: færre enn 3 gyldige analyseblokker
- `DESCRIPTIVE_ONLY`: observasjoner finnes, men ingen tilgrensende grupper har minst 3 blokker hver
- `COMPARABLE_GROUPS`: minst to tilgrensende grupper har minst 3 blokker hver

`COMPARABLE_GROUPS` betyr bare at den operative minimumsgrensen er oppfylt. Det er ikke statistisk signifikans, kausalitet eller høy evidens. Gruppeobservasjoner beholdes uavhengig av samlet status.

Detaljvisningen for terskeltrening viser tabellen under spredningsdiagrammet. Diagram og tabell bruker samme analysegrunnlag, også når sammenligning med standardanalysen er slått på. Visningen beregner ikke dose-responsen på nytt og markerer ingen gruppe som anbefalt eller optimal.

Felles gruppering, median, kvartiler, datakvalitet, sensitivitet og sammenligning ligger i `session_frequency_dose_response`. Terskelgrensene og feltnavnene er uendret.

## Historisk underbygde øktfrekvenser

Samme svar inneholder `individual_frequency_ranges`. Analysen er en ren funksjon over de allerede beregnede gyldige terskelblokkene, den eksisterende `dose_response` og analyseperioden. Den gjør ingen nye databaseoppslag, leser ikke FIT-filer og endrer ikke korrelasjon eller dose-respons. Opprinnelige grupper, også blokker med delvis klassifisering, beholdes uendret.

Formålet er å undersøke om bestemte historisk observerte terskelfrekvenser gjentatte ganger har forekommet i perioder med positiv utvikling i løpsfart ved samme puls. Analysen beregner ikke optimalt antall økter og ingen selvstendig kausal effekt. Den gir ingen treningsanbefaling.

### Datagrunnlag

Bare blokker med `threshold_valid` og opprinnelig gruppetilhørighet vurderes. Eksponeringen er `threshold_session_count` per 28 dager. Antall per uke er observert antall delt på fire, ikke anbefalt ukerytme. Gruppegrensene er de samme som i dose-responsen: `ZERO`, `ONE_TO_TWO`, `THREE_TO_FOUR`, `FIVE_TO_SIX`, `SEVEN_TO_EIGHT` og `NINE_OR_MORE`.

En blokk kan bare inngå i konsistenskontrollen når klassifiseringen er dokumentert full: `unknown_running_activity_count == 0` og `classification_coverage_pct` er 100. Manglende eller motstridende dekning behandles ikke som full dekning. Null identifiserte økter med ukjente aktiviteter er ikke dokumentert null gjennomførte økter. Blokken må også ha gyldig, helt og ikke-negativt øktantall, unik sporbar identitet, gyldige datoer, komplett TSS og endelig fartsendring.

Utelatte blokker telles separat med årsak. Median og leave-one-out beregnes på det fullt klassifiserte utvalget. Sensitivitet fra den opprinnelige dose-responsgruppen gjenbrukes ikke når utvalget er mindre.

`DESCRIPTIVE_ONLY` kan støtte konsistens innen én gruppe når de egne strenge kravene er oppfylt. Statusen dokumenterer ikke forskjell mellom grupper. `INSUFFICIENT_DATA` i dose-responsen gir ingen kunstig kvalifisering.

### Tidlig og sen periode

Hele analyseperioden deles ved sitt kronologiske midtpunkt. En blokk hører til tidlig halvdel når `load_end` er på eller før midtpunktet, ellers til sen halvdel. Gruppegrensene er de samme i begge halvdeler. For hver gruppe og halvdel oppgis antall blokker, observert minste og største øktantall, median øktantall, median ukentlig TSS, median fartsendring, antall positive, uendrede og negative blokker, og første og siste belastningsdato.

### Evidenskrav

En gruppe kan bare få status `REPEATED_POSITIVE_HISTORY` når alle disse kravene er oppfylt:

- minst fire fullt klassifiserte blokker
- minst to blokker i hver kronologisk halvdel
- strengt positiv median for hele gruppen
- strengt positiv median i begge halvdeler
- mer enn halvparten av blokkene har positiv fartsendring
- strengt positiv leave-one-out minimumsmedian

Kravene svekkes ikke fordi flere grupper gir få observasjoner. Alle grupper som oppfyller kravene returneres. Ingen gruppe velges som vinner. Observert minimum og maksimum vises. En åpen øvre gruppe med bare fem og seks observerte økter betyr fem til seks observerte, ikke støtte for høyere antall. `ZERO` kan kvalifisere historisk når null er dokumentert. Det betyr ikke at terskeløkter bør unngås.

`HIGH_LOAD_CONFOUNDING_RISK`, `HISTORICAL_CLASSIFICATION_UNCERTAIN` og øvrige klassifiseringsflagg beholdes også når konsistenskontrollen er positiv. Forskjeller i samlet TSS vises fra de ferdige blokkene. Det innføres ingen ny matematisk korreksjon. Fravær av et samvariasjonsflagg er ikke dokumentasjon på en isolert effekt.

Detaljvisningen har underseksjonen «Historisk underbygde øktfrekvenser». «Gjentatt historisk fremgang» vises bare når alle kravene er oppfylt. Når ingen gruppe kan kvalifiseres, vises årsaken. Visningen rangerer ikke frekvenser og anbefaler ingen ukerytme.

## Begrensninger

Analysen viser historisk samvariasjon og ikke årsak. Den rangerer ikke andre økttyper, beregner ikke optimal øktfrekvens og gir ingen treningsanbefaling.
