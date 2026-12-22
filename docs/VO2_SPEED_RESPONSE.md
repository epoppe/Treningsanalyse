# VO2-intervalløkter og fart ved samme puls

`GET /api/analysis/personal/vo2-speed-response` er en skrivebeskyttet, eksplorativ analyse av sammenhengen mellom antall klassifiserte VO2-intervalløkter og senere endring i observert løpsfart ved konstant puls. Den bygger på `docs/LOAD_SPEED_RESPONSE.md` og `docs/THRESHOLD_SPEED_RESPONSE.md`. Felles lasting og historisk klassifisering ligger i `classified_session_basis`. Samme grunnlag brukes av `docs/EASY_VOLUME_SPEED_RESPONSE.md`. Analysen skriver ingenting og kaller ikke Garmin. Detaljvisningen kan vise de gyldige blokkene som punkter med `vo2_session_count` mot `speed_change_pct`.

## Parametere

Samme parametere som terskelanalysen: `target_hr_bpm` med standard 150, `months` med standard 36, og `as_of_date`. `use_fit_interval_fallback` og `use_manual_session_reviews` er valgfrie og `false` som standard, og de virker uavhengig av hverandre. Se `docs/SESSION_TYPE_REVIEW.md`.

## Analyseblokker

Blokkene, hastighetsobservasjonene, pulsgrensene og prestasjonsendringen er de samme som i terskelanalysen: 21 dager referanse, 28 dager belastning og 21 dager oppfølging.

## VO2-økter

Bare `session_type == "vo2_intervals"` telles. En aktivitet telles én gang uavhengig av antall arbeidsdrag. Threshold, tempo, anaerobic, race, mixed og long_aerobic telles ikke.

LT1 og LT2 velges etter lokal observasjonsdato, på samme måte som i terskelanalysen. Fremtidige terskler brukes ikke.

`total_running_duration_minutes` er samlet løpstid, ikke tid ved VO2max. Klassifiseringen er ikke dokumentert tid ved VO2max og ikke fysiologisk bekreftet VO2max-trening.

## Hva klassifisereren faktisk gjør

`SessionClassifierService` legger til kandidaten `vo2_intervals` bare når intervallstrukturen har kvalitet `STRONG` eller `MODERATE`, minst tre arbeidsdrag skilt av restitusjon, minst to mellomliggende restitusjonsperioder og intensitetsklassen `HIGH_INTENSITY`. Reglene står i `docs/INTERVAL_STRUCTURE.md`. Terskellignende arbeidsdrag kan bidra til `threshold` og gir ikke `vo2_intervals` fra intervallregelen alene. Klassifiseringen er ikke målt oksygenopptak og ikke dokumentert tid ved VO2max.

Per aktivitet returneres `classification_confidence`, `classification_evidence`, `detected_work_repeats`, `candidate_work_laps`, `detected_recovery_segments`, `interval_structure_quality`, `interval_structure_flags`, `interval_intensity_class`, `interval_intensity_quality`, `median_work_hr_bpm`, `median_work_hr_relative_to_lt2_pct`, `work_hr_coverage_pct`, `work_bouts_above_lt2_pct`, `interval_intensity_flags`, `lap_data_available` og `historical_thresholds_available` når grunnlaget finnes. Manglende verdier konstrueres ikke.

## Kjente forvekslinger

Karakterisering etter intervallstrukturen:

- Automatiske kilometerrunder med rolig puls under LT1 gir ingen arbeidsdrag.
- Sammenhengende løping med puls i terskelsonen og automatiske kilometerrunder gir arbeidskandidater, men ett arbeidsdrag og ingen restitusjon. Slutttypen blir ikke `vo2_intervals` av intervallregelen.
- Terskelintervaller med pauser og arbeidsdragspuls mellom 92 og 100 prosent av LT2 blir `threshold` i den karakteriserte økten, ikke `vo2_intervals`.
- Sammenhengende tempoløping uten intervallrunder blir `tempo`.
- Navn som matcher konkurransemønsteret, for eksempel `10k race`, blir `race` selv om rundene lignet intervaller.
- Navnet `Oslo Maraton` matcher ikke mønsteret, fordi mønsteret leter etter `marathon`. Med intervallignende runder og pauser ble den karakteriserte økten `mixed`, ikke `vo2_intervals`.
- Progressiv økning av puls over kilometerrunder gir arbeidskandidater slått sammen uten restitusjon, og slutttypen blir ikke `vo2_intervals` av intervallregelen.

Like kilometerrunder alene avviser ikke intervalltrening. Dersom arbeid og pause ligger inne i samme automatiske runde, kan strukturen ikke leses ut. En økt som ender som `mixed` eller `race` telles ikke. Intervallstruktur er ikke bevis på tid ved VO2max.

## Kvalitet og sammenheng

En blokk må være godkjent av load-speed-response, ha minst én løpeaktivitet, minst 80 prosent klassifiseringsdekning og dokumenterbar historisk klassifisering. Ekskludering skiller mellom ingen løpeaktiviteter, manglende klassifisering, manglende historiske terskler og utilstrekkelig dekning.

Spearman beregnes mellom `vo2_session_count` og `speed_change_pct` ved minst 8 gyldige blokker, minst 3 ulike VO2-antall og variasjon i fartsendringen. Leave-one-out gjenbrukes.

Samme gyldige blokker brukes til korrelasjon mot gjennomsnittlig ukentlig TSS og mot antall terskeløkter. Absolutt korrelasjon på minst 0,7 gir `HIGH_LOAD_CONFOUNDING_RISK` eller `HIGH_THRESHOLD_CONFOUNDING_RISK`. Dette er operative heuristikker. Konstant antall terskeløkter gir ingen korrelasjon, ikke null. Samvariasjon isolerer ikke en selvstendig fysiologisk effekt.

## Dose-respons for VO2-frekvens

Samme svar inneholder `dose_response`. Den bruker de allerede beregnede gyldige VO2-blokkene og gjør ingen nye databaseoppslag, ingen ny klassifisering og ingen ny lesing av FIT-data. Eksponeringen er `vo2_session_count`, og responsen er `speed_change_pct`. `threshold_session_count`, `average_weekly_tss`, `classification_coverage_pct` og `unknown_running_activity_count` vises som supplerende felt. Analyseperioder, historiske terskler, kvalitetskrav, aktivitetsutvalg og prestasjonsendring er de samme som i korrelasjonen. Spearman-korrelasjonen beregnes uendret, og korrelasjonsstatus styrer ikke om gruppene kan vises.

`use_fit_interval_fallback` og `use_manual_session_reviews` påvirker dose-responsen bare gjennom det antallet VO2-økter som allerede er beregnet for det valgte analysegrunnlaget. Gruppegrensene er de samme for målpuls, historikk, FIT-innstilling og manuelle vurderinger.

### Gruppering

Antall VO2-økter er diskret. Gyldige blokker med `vo2_valid == True`, helt ikke-negativt øktantall, endelig `speed_change_pct`, endelig ikke-negativ `average_weekly_tss` og helt ikke-negativt `threshold_session_count` kan inngå. Samme blokk telles én gang. Null identifiserte VO2-økter er et gyldig antall.

Faste grupper for antall VO2-økter per 28 dager:

- `ZERO`: 0
- `ONE_TO_TWO`: 1–2
- `THREE_TO_FOUR`: 3–4
- `FIVE_OR_MORE`: 5 eller flere

Grensene er navngitte konstanter. De tilpasses ikke prestasjonsendringen, og grupper slås ikke sammen etter hvilke resultater som gir størst fremgang. Faktisk antall økter er den primære eksponeringsvariabelen. Ukentlig frekvens er median øktantall delt på fire. Samlet øktvarighet brukes ikke som estimat på tid ved VO2max.

### Resultat per gruppe

Hver gruppe returnerer grenser, antall blokker, median VO2-øktantall, median ukentlig frekvens, median antall terskeløkter, median ukentlig TSS, median, gjennomsnitt, kvartiler, minste og største fartsendring, antall perioder med fremgang, uendret fart og tilbakegang, andel perioder med fremgang, median klassifiseringsdekning, blokkidentiteter, datakvalitet og kvalitetsflagg. Median fartsendring er det primære resultatet. Median antall terskeløkter viser hvordan treningssammensetningen varierer mellom VO2-gruppene.

Datakvalitet:

- `NO_DATA`: ingen blokker
- `SINGLE_OBSERVATION`: én blokk. Den observerte verdien vises, uten beregnet spredning og uten sensitivitet.
- `VERY_LIMITED`: to blokker. Median og antall vises, og gruppen fremheves ikke som robust.
- `LIMITED`: tre eller fire blokker
- `MORE_OBSERVATIONS`: minst fem blokker

Tomme grupper har `block_count = 0` og `null` for udefinerte metrikker. De vises ikke som null prosent fremgang.

Hver gruppe returnerer også `fully_classified_block_count`, `partially_classified_block_count` og `unknown_running_activity_count`. Når `ZERO` har uklassifiserte aktiviteter, settes `ZERO_VO2_WITH_UNKNOWN_ACTIVITIES`. Formuleringen er «Ingen identifiserte VO2-økter». Manglende klassifisering er ikke dokumentert fravær av høyintensiv trening. Ukjente aktiviteter kan inneholde intervalltrening.

### Sammenligning, samvariasjon og sensitivitet

Tilgrensende grupper sammenlignes bare når begge har minst 3 gyldige blokker. En tom mellomliggende gruppe hoppes ikke over. Forskjellen i median fartsendring oppgis i prosentpoeng. Analysen rangerer ikke grupper og beregner ikke optimal VO2-frekvens.

Median ukentlig TSS og median antall terskeløkter vises for hver gruppe. Eksisterende `load_confounding` og `threshold_confounding` beholdes. Når absolutt Spearman-korrelasjon er minst 0,7, vises fortegnet på samvariasjonen. Positiv sammenheng med terskeløkter betyr at perioder med flere VO2-økter også hadde flere terskeløkter. Negativ sammenheng betyr at perioder med flere VO2-økter også hadde færre terskeløkter. Det er ikke dokumentasjon på at VO2-trening har erstattet terskeltrening. Forskjellen korrigeres ikke statistisk, og VO2-treningen tillegges ikke en selvstendig effekt.

For grupper med minst tre blokker fjernes én blokk om gangen, med uendrede gruppegrenser og opprinnelig gruppetilhørighet. Svaret inneholder laveste og høyeste leave-one-out-median og om fortegnet er stabilt. Dette er en følsomhetsanalyse, ikke et statistisk konfidensintervall.

Samlet status:

- `INSUFFICIENT_DATA`: færre enn 3 gyldige analyseblokker
- `DESCRIPTIVE_ONLY`: observasjoner finnes, men ingen tilgrensende grupper har minst 3 blokker hver
- `COMPARABLE_GROUPS`: minst to tilgrensende grupper har minst 3 blokker hver

`COMPARABLE_GROUPS` betyr bare at den operative minimumsgrensen er oppfylt. Det er ikke statistisk signifikans, kausalitet eller høy evidens. Gruppeobservasjoner beholdes uavhengig av samlet status.

Detaljvisningen for VO2-intervaller viser tabellen under spredningsdiagrammet. Diagram og tabell bruker samme analysegrunnlag, også når sammenligning med standardanalysen er slått på. Valg av analysegrunnlag for terskeltrening endrer ikke VO2-visningen. Visningen beregner ikke dose-responsen på nytt og markerer ingen gruppe som anbefalt eller optimal.

Felles gruppering, median, kvartiler, datakvalitet, sensitivitet og sammenligning ligger i `session_frequency_dose_response`. Terskelanalysen bruker samme hjelpere med sine egne gruppegrenser og feltnavn.

## Historisk underbygde øktfrekvenser

Samme svar inneholder `individual_frequency_ranges`. Analysen er en ren funksjon over de allerede beregnede gyldige VO2-blokkene, den eksisterende `dose_response` og analyseperioden. Den gjør ingen nye databaseoppslag, leser ikke FIT-filer og endrer ikke korrelasjon, dose-respons eller arbeidstidsanalysen. Opprinnelige grupper, også blokker med delvis klassifisering, beholdes uendret.

Formålet er å undersøke om bestemte historisk observerte VO2-frekvenser gjentatte ganger har forekommet i perioder med positiv utvikling i løpsfart ved samme puls. Analysen beregner ikke optimalt antall økter og ingen selvstendig kausal effekt. Den gir ingen treningsanbefaling.

### Datagrunnlag

Bare blokker med `vo2_valid` og opprinnelig gruppetilhørighet vurderes. Eksponeringen er `vo2_session_count` per 28 dager. Antall per uke er observert antall delt på fire, ikke anbefalt ukerytme. Gruppegrensene er de samme som i dose-responsen: `ZERO`, `ONE_TO_TWO`, `THREE_TO_FOUR` og `FIVE_OR_MORE`. Median antall terskeløkter vises som kontekst.

En blokk kan bare inngå i konsistenskontrollen når klassifiseringen er dokumentert full: `unknown_running_activity_count == 0` og `classification_coverage_pct` er 100. Manglende eller motstridende dekning behandles ikke som full dekning. Null identifiserte økter med ukjente aktiviteter er ikke dokumentert null gjennomførte økter. Blokken må også ha gyldig, helt og ikke-negativt øktantall, unik sporbar identitet, gyldige datoer, komplett TSS og endelig fartsendring.

Utelatte blokker telles separat med årsak. Median og leave-one-out beregnes på det fullt klassifiserte utvalget. Sensitivitet fra den opprinnelige dose-responsgruppen gjenbrukes ikke når utvalget er mindre.

`DESCRIPTIVE_ONLY` kan støtte konsistens innen én gruppe når de egne strenge kravene er oppfylt. Statusen dokumenterer ikke forskjell mellom grupper. `INSUFFICIENT_DATA` i dose-responsen gir ingen kunstig kvalifisering.

### Tidlig og sen periode

Hele analyseperioden deles ved sitt kronologiske midtpunkt. En blokk hører til tidlig halvdel når `load_end` er på eller før midtpunktet, ellers til sen halvdel. Gruppegrensene er de samme i begge halvdeler. For hver gruppe og halvdel oppgis antall blokker, observert minste og største øktantall, median øktantall, median ukentlig TSS, median antall terskeløkter, median fartsendring, antall positive, uendrede og negative blokker, og første og siste belastningsdato.

### Evidenskrav

En gruppe kan bare få status `REPEATED_POSITIVE_HISTORY` når alle disse kravene er oppfylt:

- minst fire fullt klassifiserte blokker
- minst to blokker i hver kronologisk halvdel
- strengt positiv median for hele gruppen
- strengt positiv median i begge halvdeler
- mer enn halvparten av blokkene har positiv fartsendring
- strengt positiv leave-one-out minimumsmedian

Kravene svekkes ikke fordi flere grupper gir få observasjoner. Alle grupper som oppfyller kravene returneres. Ingen gruppe velges som vinner. Observert minimum og maksimum vises. `FIVE_OR_MORE` med bare fem og seks observerte økter betyr fem til seks observerte, ikke støtte for sju eller ti. `ZERO` kan kvalifisere historisk når null er dokumentert. Det betyr ikke at VO2-økter bør unngås.

`HIGH_LOAD_CONFOUNDING_RISK`, `HIGH_THRESHOLD_CONFOUNDING_RISK`, `HISTORICAL_CLASSIFICATION_UNCERTAIN` og øvrige klassifiseringsflagg beholdes også når konsistenskontrollen er positiv. Forskjeller i samlet TSS og antall terskeløkter vises fra de ferdige blokkene. Det innføres ingen ny matematisk korreksjon. Fravær av et samvariasjonsflagg er ikke dokumentasjon på en isolert effekt.

Detaljvisningen har underseksjonen «Historisk underbygde øktfrekvenser». «Gjentatt historisk fremgang» vises bare når alle kravene er oppfylt. Når ingen gruppe kan kvalifiseres, vises årsaken. Visningen rangerer ikke frekvenser og anbefaler ingen ukerytme.

## Samlet høyintensiv arbeidstid

Samme svar kan inneholde `work_duration_response`. Frekvensanalysen og `vo2_valid` er uendret. Arbeidstidsanalysen har egen status og feltet `high_intensity_work_valid`.

Historisk klassifisering gjenbruker `classifier._interval_structure()` og `build_interval_work_summary()`. Bare aggregater lagres: `work_duration_seconds`, `high_intensity_work_duration_seconds`, `work_duration_complete`, `work_duration_quality`, `work_hr_coverage_pct`, `interval_intensity_class`, `interval_intensity_quality`, `interval_structure_quality` og `interval_structure_source`. Individuelle arbeidsdrag returneres ikke for hele historikken. Strukturen leses ikke på nytt fra FIT når den allerede finnes.

Eksponeringen er `high_intensity_work_minutes_per_week`. Den er summen av dokumentert `high_intensity_work_duration_seconds` for aktiviteter med effektiv økttype `vo2_intervals` i belastningsperioden, delt på 60 og deretter på fire. Kvalitetskravene er de samme som i `docs/INTERVAL_WORK_SUMMARY.md`. Arbeidstid konstrueres ikke fra aktivitetsvarighet, antall arbeidsdrag, gjennomsnittspuls, Training Effect eller manuell klassifisering alene. En manuelt klassifisert VO2-økt uten dokumentert arbeidstid er en manglende måling.

Tre mål holdes atskilt: antall klassifiserte VO2-intervalløkter, samlet dokumentert arbeidstid i disse øktene, og registrert tid med puls over LT2. De summeres ikke. Arbeidstid er hele varigheten av identifiserte arbeidsdrag i en samlet høyintensiv intervallstruktur. Det er ikke fysiologisk tid ved VO2max.

En blokk må være `vo2_valid` før `high_intensity_work_valid` kan være sann. Når blokken har identifiserte VO2-økter, kreves dokumentert høyintensiv arbeidstid for samtlige. Delvis arbeidstid beholdes diagnostisk, men blokken utelates. Observert arbeidstid skaleres ikke opp.

Ingen identifiserte VO2-økter kan være en gyldig nullobservasjon når `vo2_valid` er sann, alle relevante løpeaktiviteter er klassifisert og det ikke finnes uavklarte målinger som tilsier mulig manglende høyintensiv arbeidstid. Da returneres null registrerte minutter med forklaringen «Ingen identifiserte VO2-økter i perioden.» Det betyr ikke at høyintensiv trening ikke er gjennomført. Uklassifiserte aktiviteter gir usikkert grunnlag. Klassifiserte VO2-økter med manglende arbeidstid gir manglende eksponeringsverdi, ikke null minutter.

Spearman mellom `high_intensity_work_minutes_per_week` og `speed_change_pct` krever minst 8 gyldige blokker, minst 3 ulike eksponeringsnivåer og variasjon i fartsendringen. `matched_block_comparison` beregner frekvens mot fart, arbeidstid mot fart og frekvens mot arbeidstid på nøyaktig de samme arbeidstidsgodkjente blokkene. Den opprinnelige frekvensanalysen beholder sitt eget blokkutvalg. Samvariasjon med ukentlig TSS, antall terskeløkter og øktfrekvens flagges ved absolutt korrelasjon på minst 0,7. Dette er ikke statistisk justering.

Dose-respons grupperer uavrundet arbeidstid per uke i 0, over 0 til under 10, 10 til under 20, 20 til under 30 og 30 minutter eller mer. Grensene er beskrivende kategorier, ikke anbefalte treningsdoser.

Detaljvisningen har et lokalt valg mellom antall økter og samlet arbeidstid. Standard er antall økter. Valget gjør ingen nytt API-kall.

## Begrensninger

Analysen viser historisk samvariasjon og ikke årsak. Den rangerer ikke treningstyper, beregner ikke optimal øktfrekvens og gir ingen treningsanbefaling. Registrert arbeidstid er ikke fysiologisk tid ved VO2max.
