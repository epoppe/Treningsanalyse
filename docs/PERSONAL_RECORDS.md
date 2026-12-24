# Personlig rekordarkiv

Rekordarkivet identifiserer personlige prestasjoner fra lagrede aktiviteter og tidsserier. Originale målinger overskrives ikke.

## Hva som fantes fra før

- `personal_records` lagrer lengste distanse, lengste varighet, høyeste snittfart og flest høydemeter for hele aktiviteten.
- `PerformanceMetricsService` bygger duration curves for fart og effekt. Den fjerner de første ti minuttene og bruker ikke distansevinduer. Et vindu på 600 i den kurven er 600 sekunder, ikke 600 meter.
- `PbProbabilityCalibrationService` leser `personal_records` for typene `5k`, `10k`, `half_marathon` og `marathon`. De typene skrives ikke av den gamle oppdateringen, så kalibreringen faller tilbake på hele aktiviteter i et distansevindu.
- Segment- og rutemoduler lagrer passeringer og geografiske grupper.
- Garmin-integrasjonen importerer ikke personlige rekordhendelser.

## Arkitektur

Beregningene ligger i `backend/app/services/records/`. API ligger under `/api/records`. Frontend viser ferdige resultater på `/rekorder`.

Standardtidsgrunnlag er elapsed time. Distanse kommer fra FIT-distanse når serien er tilgjengelig, ellers fra fartsintegrasjon. En kortere aktivitet skaleres ikke opp til måldistansen.

## Perioder

Arkivet skiller personlig rekord, årsbeste, beste siste 365 dager og beste i valgt periode. Årsbeste følger lokal kalenderdato.

## Varsler

Historisk førstegangsanalyse merker hendelser som historiske og viser dem ikke som nye dashboardvarsler. Nye aktiviteter kan gi interne varsler. Eksterne meldinger er ikke innført.

## Modelljusterte rekorder

Temperatur- og terrengjusterte kategorier krever validert modell fra 7B.9. Når modellen ikke er validert, er kategoriene utilgjengelige. Observerte rekorder påvirkes ikke.

## Beregning

Distansevinduer bruker elapsed time og lineær interpolasjon. Både start på knekkpunkt med interpolert slutt og slutt på knekkpunkt med interpolert start vurderes. En aktivitet som er kortere enn måldistansen skaleres ikke opp. Pulsbegrensede vinduer søkes med steg 8 m og finjustering 0,5 m, og kvalifisering bruker uavrundet tidsvektet snittpuls.

Etter ny aktivitet oppdateres bare berørte rekorddefinisjoner. Historisk førstegangsanalyse merker hendelsene som historiske. Hovedsynken oppdaterer arkivet etter FIT-batch, og FIT-nedlasting gjør det samme etter rute- og segmentmatching. Senere geografisk berikelse endrer behandlingshash og gir ny analyse uten duplikatvarsler.

## Ytelse og begrensninger

Målte tider og arkivtall står i `docs/RECORD_VALIDATION.md`. Cachet oversikt og distansetabell ligger under de oppsatte målene. Segmentrekorder vises når segmentpasseringer finnes. Korte GPS-distanser og tredemølle går til manuell kontroll.
