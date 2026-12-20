# Manuell vurdering av økttype

Brukeren kan bekrefte, korrigere eller tilbakestille den automatiske økttypen for en løpeaktivitet. Den automatiske klassifiseringen lagres ved siden av vurderingen, slik at de kan sammenlignes senere.

Eksisterende analyser, TSS, coaching og readiness leser fortsatt bare den automatiske klassifiseringen. `effective_session_type` brukes bare i aktivitetsdetaljen.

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

`GET` returnerer gjeldende automatisk klassifisering, lagret vurdering og øyeblikksbildet fra vurderingstidspunktet. Automatisk type, score og algoritmeversjon hentes på serveren.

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

## Begrensninger

- Klassifiseringsalgoritmen er uendret.
- Brukervurderinger trener ikke klassifisereren.
- Historiske analyser, TSS, coaching og readiness bruker ikke `manual_session_type` eller `effective_session_type`.
- Garmin-synkronisering og FIT-normalisering er uendret. En resynk av aktiviteten sletter ikke vurderingsraden.
- Det finnes ingen masseklassifisering og ingen historisk reberegning.
