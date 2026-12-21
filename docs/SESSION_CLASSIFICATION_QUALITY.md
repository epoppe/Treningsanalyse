# Samsvar mellom automatisk økttype og manuell vurdering

`GET /api/analysis/personal/session-classification-quality` er en skrivebeskyttet analyse av samsvar med manuelt vurderte økter. Den bruker lagrede vurderinger fra `docs/SESSION_TYPE_REVIEW.md`. Den endrer ikke klassifisering, treningsresponsanalyser, coaching eller readiness.

## Datagrunnlag

Perioden følger samme historikkvindu som de andre historiske analysene: `history_window`, der siste komplette dag er dagen før `as_of_date`. Standard er 36 måneder. Tillatte verdier er 3, 6, 12, 24 og 36.

Aktiviteter velges etter lokal aktivitetsdato. Bare løp uten tredemølle inngår, samme filter som klassifiseringstjenesten. Runder lastes ikke.

En vurdering brukes når lokal dato for `reviewed_at` er på eller før `as_of_date`. Vurderingsdatoen sammenlignes ikke med aktivitetsdatoen.

Gyldig vurdering har status `CONFIRMED` eller `CORRECTED` og en manuell type blant de kjente økttypene. `unknown` er ikke en manuell referansekategori.

Lagrede felt som brukes:

- `manual_session_type`
- `review_status`
- `reviewed_at`
- `predicted_session_type_at_review`
- `predicted_confidence_at_review`
- `classifier_version_at_review`

`classification_source_at_review` lagres ved vurderingen, men inngår ikke i samsvarsberegningen.

Datamodellen lagrer bare siste aktive vurdering per aktivitet. Overskrevne eller slettede vurderinger kan ikke rekonstrueres. En tilbakestilt vurdering teller som ikke vurdert.

## Prediksjon

Sammenligningen bruker `predicted_session_type_at_review`. Dagens klassifiserer kjøres ikke. `effective_session_type` brukes ikke, fordi den kan være lik den manuelle typen og dermed gi kunstig høyt samsvar.

## Definisjoner og nevnere

- `total_running_activity_count`: unike løpeaktiviteter i perioden
- `reviewed_activity_count`: gyldige vurderinger
- `unreviewed_activity_count`: aktiviteter uten vurdering som var tilgjengelig på referansedatoen
- `invalid_review_count`: vurderingsrader med ugyldig status eller ugyldig manuell type
- `review_coverage_pct`: `reviewed_activity_count / total_running_activity_count`
- `known_prediction_count`: gyldige vurderinger med lagret kjent automatisk type
- `unknown_prediction_count`: gyldige vurderinger med lagret `unknown`
- `missing_prediction_count`: gyldige vurderinger uten brukbar lagret prediksjon
- `matched_count`: kjent prediksjon som er lik manuell type
- `mismatched_count`: sammenlignbare vurderinger som ikke er samsvar, inklusive automatisk `unknown`

`agreement_pct` = `matched_count / known_prediction_count`.

`end_to_end_agreement_pct` = `matched_count / (known_prediction_count + unknown_prediction_count)`.

Manglende prediksjon inngår i ingen av disse nevnerne. Når nevneren er 0, returneres `null`. Ingen vurderinger gir ikke 0 prosent.

Prosentmål returneres fra 0 til 100. Precision, recall og F1 returneres fra 0 til 1.

## Per økttype

Referansen er manuell type. For hver kjent økttype beregnes `actual_count`, `predicted_count`, `true_positive`, `false_positive`, `false_negative`, `precision`, `recall` og `f1_score`.

Automatisk `unknown` med kjent manuell type teller som falsk negativ for den manuelle typen. Null i nevner gir `null`. Hvis både precision og recall er 0, er F1 udefinert og returneres som `null`.

## Forvekslingsmatrise

Radene er manuell type i rekkefølgen til `SESSION_TYPES` uten `unknown`. Kolonnene er predikert type, inklusive `unknown`.

`common_confusions` lister kjente typer som ble predikert som en annen kjent type. `unknown_predictions` rapporteres separat. Korrekte treff er ikke med. `percentage_of_manual_type` er andelen av den manuelle typen.

## Klassifiseringsscore

Bare kjente prediksjoner med endelig score fra 0 til og med 1 inngår. Intervallene er 0,00 til under 0,50, 0,50 til under 0,65, 0,65 til under 0,80, 0,80 til under 0,90 og 0,90 til og med 1,00.

Manglende og ugyldige scorer, inkludert NaN og uendelig, rapporteres separat. Scoren er ikke en kalibrert sannsynlighet.

## Datamengde og flagg

Sammenlignbare vurderinger er gyldige vurderinger med lagret prediksjon, inklusive `unknown`.

- 0: `NO_DATA`
- 1–9: `VERY_LIMITED`
- 10–29: `LIMITED`
- 30–99: `MODERATE`
- 100 eller flere: `EXTENSIVE`

Dette beskriver datamengde, ikke om utvalget er representativt.

Flagg:

- `INSUFFICIENT_REVIEWS`: færre enn 10 sammenlignbare vurderinger
- `LOW_REVIEW_COVERAGE`: vurderingsdekning under 50 prosent
- `POSSIBLE_SELECTION_BIAS`: lav dekning, eller flere korrigeringer enn bekreftelser
- `MANY_CORRECTIONS_FEW_CONFIRMATIONS`: flere korrigeringer enn bekreftelser
- `MIXED_CLASSIFIER_VERSIONS`: mer enn én lagret algoritmeversjon
- `MISSING_PREDICTION_SNAPSHOTS`: minst én vurdering mangler lagret prediksjon

Ikke-vurderte aktiviteter antas ikke å være korrekt klassifisert.

## Algoritmeversjoner

Versjonene grupperes etter `classifier_version_at_review`. For hver versjon returneres antall vurderte aktiviteter, antall sammenlignbare vurderinger og `agreement_pct`. Manglende versjon rapporteres separat. Versjonene rangeres ikke.

## Utvalgsskjevhet

Brukeren ser algoritmens forslag før vurderingen og kan påvirkes av det. Resultatet er samsvar med manuelt vurderte økter, ikke dokumentert treffsikkerhet for alle aktiviteter.

## Visning i appen

Fanen Personlig på `/analyse` viser samsvaret etter «Fart ved samme puls» og før målhistorikken. Komponenten heter `SessionClassificationQuality` og leser det samme endepunktet. Den skriver ingenting og endrer ikke beregningene.

Standardperiode er 36 måneder. Tillatte perioder er 3, 6, 12, 24 og 36. Referansedato sendes som `day` når den finnes; ellers bruker API-et dagens dato.

Hovedvisningen viser `agreement_pct` sammen med antall samsvar og kjente prediksjoner, antall vurderte løpeturer og `review_coverage_pct`. Stolpene per økttype bruker `recall`, som returneres fra 0 til 1 og vises som prosent. `agreement_pct` og `review_coverage_pct` returneres allerede fra 0 til 100.

Resultatet er samsvar med manuelt vurderte økter. Det er ikke dokumentert treffsikkerhet for alle aktiviteter. Manglende prosent vises som strek, ikke som 0 prosent.

## API

`GET /api/analysis/personal/session-classification-quality`

- `months`: standard 36
- `as_of_date`: referansedag
- `day`: eldre alias for samme dato

Svaret inneholder parametere, dekning, samlet samsvar, resultat per økttype, forvekslingsmatrise, vanlige forvekslinger, samsvar per scoreintervall, algoritmeversjoner, datamengde, kvalitetsflagg og begrensninger.

## Begrensninger

- Klassifiseringsalgoritmen kjøres ikke og endres ikke.
- Analysen leser ikke FIT-filer og kaller ikke Garmin.
- Det gjøres ingen kalibrering og ingen modelltrening.
- Tidligere analyser er uendret.
