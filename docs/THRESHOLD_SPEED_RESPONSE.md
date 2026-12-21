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

## Begrensninger

Analysen viser historisk samvariasjon og ikke årsak. Den rangerer ikke andre økttyper, beregner ikke optimal øktfrekvens og gir ingen treningsanbefaling.
