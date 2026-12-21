# Manuell vurdering av økttype

Brukeren kan bekrefte, korrigere eller tilbakestille den automatiske økttypen for en løpeaktivitet. Den automatiske klassifiseringen lagres ved siden av vurderingen, slik at de kan sammenlignes senere.

Aktivitetsdetaljen viser både automatisk og manuell økttype. De historiske treningsresponsanalysene kan valgfritt bruke den effektive økttypen. TSS, coaching og readiness leser fortsatt bare den automatiske klassifiseringen.

## Datamodell

Vurderingen ligger i `session_type_reviews`, ikke i `athlete_feedback`.

`AthleteFeedback` brukes av coaching til å velge registrerte tilbakemeldinger, og `recorded_at` er tidspunktet feedbacken ble tilgjengelig. En egen tabell gjør at en vurdering uten RPE ikke blir en ny feedback-rad, og at en vurdering ikke flytter tidspunktet for tidligere RPE eller kommentarer.

Én rad per aktivitet:

- `manual_session_type`
- `review_status`: `CONFIRMED` eller `CORRECTED`
- `reviewed_at`
- `predicted_session_type_at_review`
- `predicted_confidence_at_review`
- `classifier_version_at_review`
- `classification_source_at_review`

`UNREVIEWED` betyr at det ikke finnes en rad.

Tillatte manuelle typer er `SESSION_TYPES` uten `unknown`: `recovery_run`, `easy_aerobic`, `long_aerobic`, `steady`, `tempo`, `threshold`, `vo2_intervals`, `anaerobic`, `race`, `mixed`.

## Migrering

Alembic-revisjon `a4c8e2b91f70` oppretter tabellen. Revisjonen følger `f3a91c0e7b44`.

Migreringen legger bare til den nye tabellen. Eksisterende `athlete_feedback` og aktiviteter endres ikke. Oppstart kjører `alembic upgrade head` som før.

## API

Alle kall gjelder én aktivitet. Aktivitetslisten klassifiserer ikke økter.

- `GET /api/activities/{activity_id}/classification`
- `PUT /api/activities/{activity_id}/classification`
- `DELETE /api/activities/{activity_id}/classification`

`GET` returnerer gjeldende automatisk klassifisering, lagret vurdering og øyeblikksbildet fra vurderingstidspunktet. Automatisk type, score og algoritmeversjon hentes på serveren. Samme svar kan inneholde `interval_work_summary` med arbeidstid og arbeidsdrag fra den valgte intervallstrukturen. Se `docs/INTERVAL_WORK_SUMMARY.md`. Manuell økttype endrer ikke dette sammendraget.

`PUT` tar `decision` (`confirm` eller `correct`), valgfri `session_type` ved korrigering, og `expected_automatic_session_type` pluss `expected_classifier_version` fra visningen. Backend lagrer øyeblikksbildet fra den klassifiseringen serveren nettopp beregnet. Hvis visningen og den nye beregningen er ulike, svarer API-et `409` og lagrer ikke.

`confirm` av `unknown` avvises med `422`. Ugyldig økttype gir `422`. Ukjent aktivitet gir `404`. Ikke-løp gir `422`.

`DELETE` sletter bare vurderingsraden. RPE, smerte, motivasjon, session feel, bein og kommentarer blir stående.

`GET` og `PUT` for `/api/activities/{activity_id}/feedback` er uendret. Lagring av feedback skriver ikke til `session_type_reviews`.

`use_fit_interval_fallback` er valgfri og `false` som standard, samme som i de historiske analysene.

## Vurderingsstatus

Backend setter status:

- `UNREVIEWED`: ingen aktiv vurdering
- `CONFIRMED`: brukeren bekreftet den automatiske typen som ble vist, og den typen lagres
- `CORRECTED`: brukeren valgte en annen type, eller klassifiserte en økt som var `unknown`

Tilbakestilling fjerner den aktive vurderingen.

## Algoritmeendringer

`GET` skiller tre verdier:

- gjeldende automatisk klassifisering
- automatisk klassifisering da vurderingen ble lagret
- brukerens registrerte økttype

En senere endring i klassifiseringsalgoritmen oppdaterer ikke en lagret vurdering. Sammenligningen kan derfor bruke både vurderingen og klassifiseringen fra vurderingstidspunktet.

Manglende historiske terskler gir `unknown` og ingen klassifiseringsscore. Det resultatet skal ikke bekreftes. Scoren er en intern klassifiseringsverdi, ikke en kalibrert sannsynlighet.

Kilden som faktisk ble brukt, returneres som `ACTIVITY_LAPS`, `FIT_TIMESERIES` eller `NONE`. FIT-reservekilden er av med standardinnstillingen.

## Bruk i treningsresponsanalysene

`GET /api/analysis/personal/threshold-speed-response`, `vo2-speed-response` og `easy-volume-speed-response` tar `use_manual_session_reviews`. Standardverdien er `false`. Da er resultatene de samme som før, og `session_type_reviews` leses ikke.

Parameteren er uavhengig av `use_fit_interval_fallback`. Alle fire kombinasjoner er gyldige. Fanen Personlig kan slå på vurderingen i treningsresponsoversikten og sammenligne med standardanalysen. Se `docs/PERSONAL_ANALYSIS.md`.

`resolve_effective_session_type` i `classified_session_basis.py` velger økttypen. Den automatiske klassifiseringen beregnes først og overskrives ikke i klassifiseringscachen.

Prioritering når vurderinger er aktivert:

- `CORRECTED`: bruk lagret `manual_session_type` når vurderingen er gyldig.
- `CONFIRMED`: bruk økttypen brukeren bekreftet, også om algoritmen senere klassifiserer økten annerledes.
- `UNREVIEWED` eller tilbakestilt vurdering: bruk dagens automatiske klassifisering.
- Ugyldig lagret vurdering: behold automatisk klassifisering og sett `manual_review_invalid`.
- Automatisk `unknown` med gyldig manuell type: bruk den manuelle typen som treningskategori.

Kildekategorier: `AUTOMATIC`, `USER_CONFIRMED`, `USER_CORRECTED`, `UNKNOWN`.

`reviewed_at` lagres i UTC og sammenlignes som lokal kalenderdato i `ACTIVITY_TIMEZONE`. En vurdering brukes når den lokale vurderingsdatoen er på eller før `as_of_date`. Vurderingsdatoen sammenlignes ikke med aktivitetens gjennomføringsdato. En gammel økt som korrigeres i dag, inngår i dagens analyse. En analyse med referansedato før korrigeringen bruker den ikke.

Datamodellen lagrer bare siste aktive vurdering per aktivitet. Overskrevne eller slettede vurderinger kan ikke rekonstrueres. Denne leveransen legger ikke til en historikktabell.

Manuell vurdering kan gi kjent økttype selv om historisk LT1 eller LT2 mangler. `historical_thresholds_documented` settes likevel ikke til sann. Blokker uten dokumenterte historiske terskler forblir ekskludert. `manual_classified_without_thresholds_count` teller slike aktiviteter.

Når vurderinger er aktivert, telles terskeløkter, VO2-økter og rolig løpsvolum etter effektiv økttype. Samlet løpsvarighet, TSS og observert fartsendring er de samme som uten vurderinger.

Når funksjonen er aktivert, returnerer hver analyseblokk `running_activity_count`, `automatically_classified_count`, `effectively_classified_count`, `reviewed_activity_count`, `confirmed_activity_count`, `corrected_activity_count`, `classification_changed_count`, `automatic_classification_coverage_pct`, `effective_classification_coverage_pct`, `manual_review_coverage_pct` og `manual_classified_without_thresholds_count`. `corrected_activity_count` er antall korrigerte vurderinger. `classification_changed_count` er antall aktiviteter der effektiv type avviker fra dagens automatiske klassifisering.

`manual_session_review_summary` summerer unike aktiviteter og viser `classification_transitions`, for eksempel `easy_aerobic -> threshold`. Overgangene beskriver hvordan vurderingene endrer analysegrunnlaget. De er ikke et mål på algoritmens treffsikkerhet.

## Samsvar med manuelle vurderinger

`GET /api/analysis/personal/session-classification-quality` sammenligner lagret `predicted_session_type_at_review` med brukerens vurdering. Se `docs/SESSION_CLASSIFICATION_QUALITY.md`. Analysen kjører ikke klassifiseringen på nytt og bruker ikke `effective_session_type` som prediksjon.

## Begrensninger

- Klassifiseringsalgoritmen er uendret.
- Brukervurderinger trener ikke klassifisereren.
- TSS, coaching og readiness bruker ikke `manual_session_type` eller `effective_session_type`.
- Treningsresponsanalysene bruker manuelle vurderinger bare når `use_manual_session_reviews=true`. Se avsnittet under.
- Garmin-synkronisering og FIT-normalisering er uendret. En resynk av aktiviteten sletter ikke vurderingsraden.
- Det finnes ingen masseklassifisering og ingen historisk reberegning.
