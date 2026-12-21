# Rolig løpsvolum og fart ved samme puls

`GET /api/analysis/personal/easy-volume-speed-response` er en skrivebeskyttet, eksplorativ analyse av sammenhengen mellom klassifisert rolig løpsvolum og senere endring i observert løpsfart ved konstant puls. Den bygger på `docs/LOAD_SPEED_RESPONSE.md`, `docs/THRESHOLD_SPEED_RESPONSE.md` og `docs/VO2_SPEED_RESPONSE.md`. Felles lasting og historisk klassifisering ligger i `classified_session_basis`. Analysen skriver ingenting og kaller ikke Garmin. Detaljvisningen kan vise gyldige blokker som punkter med `easy_session_minutes_per_week` eller `long_aerobic_minutes` mot `speed_change_pct`. Begge bruker `easy_volume_valid`.

## Parametere

Samme parametere som de andre treningsresponsanalysene: `target_hr_bpm` med standard 150, `months` med standard 36, og `as_of_date`. `use_fit_interval_fallback` og `use_manual_session_reviews` er valgfrie og `false` som standard, og de virker uavhengig av hverandre. Se `docs/SESSION_TYPE_REVIEW.md`.

## Analyseblokker

Blokkene, hastighetsobservasjonene, pulsgrensene og prestasjonsendringen er de samme som i belastnings-, terskel- og VO2-analysen: 21 dager referanse, 28 dager belastning og 21 dager oppfølging.

## Rolig løpsvolum

Rolig volum er registrert varighet av aktiviteter klassifisert som `recovery_run`, `easy_aerobic` eller `long_aerobic`. `steady`, `tempo`, `threshold`, `vo2_intervals`, `anaerobic`, `race`, `mixed` og `unknown` inngår ikke.

`easy_session_minutes` er summen av `recovery_run_minutes`, `easy_aerobic_minutes` og `long_aerobic_minutes`. Langturer telles én gang i samlet rolig volum og rapporteres også separat. `easy_session_minutes_per_week` er dette volumet delt på 4.

Dette er samlet varighet av klassifiserte rolige aktiviteter. Det er ikke målt tid under LT1 og ikke tid i pulssone 1 eller 2. Denne analysen endrer ikke TSS eller prestasjonsmålet. Intervallidentifikasjonen i klassifisereren er beskrevet i `docs/INTERVAL_STRUCTURE.md` og kan endre hvilken `session_type` en økt får.

LT1 og LT2 velges etter lokal observasjonsdato. Fremtidige terskler brukes ikke.

## Varighet og dekning

Varighet leses fra aktivitetens registrerte `duration`. `None`, NaN, uendelig, negative verdier, null og andre ugyldige tall erstattes ikke med null.

`classification_coverage_pct` er andelen klassifiserte løpeaktiviteter. `classified_duration_coverage_pct` er andelen av kjent løpstid som tilhører klassifiserte aktiviteter. En uklassifisert langtur kan derfor senke tidsdekningen mer enn aktivitetsdekningen.

En blokk krever godkjenning fra load-speed-response, gyldig varighet for alle relevante løpeaktiviteter, minst 80 prosent klassifiseringsdekning målt i aktiviteter og målt i kjent varighet, og dokumenterbart historisk klassifiseringsgrunnlag. Tersklene er konstanter i tjenesten.

Ved delvis klassifisering er rapportert rolig volum identifisert volum. `possible_easy_volume_underestimate` viser at volumet kan være undervurdert.

## Sammenheng og samvariasjon

Primær Spearman-korrelasjon beregnes mellom `easy_session_minutes_per_week` og `speed_change_pct`. Sekundær korrelasjon beregnes separat mellom `long_aerobic_minutes` og `speed_change_pct` på de samme gyldige blokkene. Utilstrekkelig langtursgrunnlag ugyldiggjør ikke hovedanalysen. Langturskorrelasjonen dokumenterer ikke en selvstendig effekt utover samlet rolig volum.

Samme gyldige blokker brukes til korrelasjon mot gjennomsnittlig ukentlig TSS, samlet løpstid, antall terskeløkter og antall VO2-økter. Absolutt korrelasjon på minst 0,7 gir diagnostiske flagg. Rolig volum inngår i samlet løpsvolum, så høy korrelasjon med `total_running_minutes` kan delvis være matematisk forventet. Kontrollene er operative heuristikker, ikke statistisk justering.

## Begrensninger

Analysen viser historisk samvariasjon og ikke årsak. Den rangerer ikke treningstyper, optimaliserer ikke treningsvolum, anbefaler ikke en andel rolig trening og gir ingen treningsanbefaling.
