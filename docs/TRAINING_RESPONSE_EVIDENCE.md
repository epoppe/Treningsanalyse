# Samlet historisk evidens for treningsrespons

`GET /api/analysis/personal/training-response-evidence` samler de eksisterende analysene av individuelle ukentlige TSS-områder, terskelfrekvenser og VO2-frekvenser.

Formålet er å vise hvor mye av den historiske evidensen som kommer fra de samme 70-dagersblokkene. Tre analyser som støttes av de samme fire blokkene er 12 blokkmedlemskap og 4 unike historiske blokker. Det telles ikke som 12 uavhengige observasjoner.

## Felles grunnlag

Vurderingen bruker én `as_of_date`, én målpuls, én historikklengde og ett klassifiseringsgrunnlag for terskel og VO2. Blokkene er de eksisterende 21/28/21-dagersblokkene.

`load_speed_response` lastes én gang. Løpeaktiviteter lastes og klassifiseres én gang når terskel og VO2 deler klassifiseringsgrunnlag. Den delte basispayloaden endres ikke. FIT-reserve aktiveres ikke automatisk. Analysen skriver ikke til databasen og kaller ikke Garmin.

Den eldre `training_response_service.py` inngår ikke. Den bruker andre vinduer og residualiserte utfall.

## Sporbar blokkidentitet

Kanonisk identitet er `block_identity` fra `load_dose_response_service.py`.

Gruppene i `individual_load_ranges` og `individual_frequency_ranges` har i tillegg `block_ids` for blokkene som faktisk inngikk i evidensutvalget:

- TSS: blokkene som inngikk i tids- og konsistenskontrollen.
- Terskel og VO2: den fullt klassifiserte delmengden, ikke alle `block_ids` fra dose-responsen.

Manglende, dupliserte eller ikke-sporbare identiteter blir ikke selvstendig evidens. Medlemskap rekonstrueres ikke fra gruppeintervaller eller antall. Mangler proveniens, er overlappet ukjent.

## Overlapp og samtidighet

A er kvalifiserte TSS-blokker, B kvalifiserte terskelblokker og C kvalifiserte VO2-blokker. Svaret oppgir unike antall, summen av medlemskap, unionen, parvise fellesblokker og hvor mange blokker som inngår i én, to eller tre analyser.

For blokker som tilhører flere kvalifiserte grupper, vises hvilke observerte områder og frekvenser som faktisk forekom samtidig. En kombinasjon bygges ikke når gruppene aldri har forekommet samtidig. Samtidighet er ikke dokumentasjon på selvstendig effekt, og det gis ingen anbefalt kombinasjon.

`HIGH_LOAD_CONFOUNDING_RISK`, `HIGH_THRESHOLD_CONFOUNDING_RISK` og historisk klassifiseringsusikkerhet beholdes. Fravær av et flagg er ikke dokumentasjon på at samvariasjon mangler.

## Restitusjon

Restitusjonsdekningen fra 5C.5f er separat kontekst. Nettene, dagene, øktparene og treningsblokkene slås ikke sammen, og korrelasjonene vektes ikke. Når dekningen ikke er hentet, vises «Ikke kontrollert». En analyse som ikke kan beregnes, er ikke dokumentasjon på dårlig restitusjon.

## Avgrensning

Vurderingen gir ingen samlet evidensscore, tillitsprosent, optimalt TSS eller anbefalt treningsoppsett. Kvalifikasjonskravene fra 5C.6a og 5C.6b er uendret.
