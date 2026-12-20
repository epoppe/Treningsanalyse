# Kombinert temperatur- og stigningsjustert puls

`GET /api/analysis/personal/segment-hr-history?adjustment_mode=combined` viser en valgfri, retrospektiv justering av månedlig puls. Standard er `adjustment_mode=none`, og da er den observerte historikken uendret. `temperature_adjustment=true` tilsvarer fortsatt `adjustment_mode=temperature`. Hvis begge parametrene sendes og angir ulike visninger, svarer API-et med 400.

Observerte pulsverdier endres ikke. Justerte verdier lagres ikke.

## Referanse og formel

- Temperatur: 10 °C
- Stigning: 0 %
- Hastighet: eksisterende standardiserte hastigheter

```
temperature_effect = temperature_coefficient * (observed_temperature - 10)
grade_effect = grade_coefficient * (observed_grade_pct - 0)
combined_adjusted_hr = observed_hr - temperature_effect - grade_effect
```

Stigning er allerede lagret i prosentpoeng og deles ikke på 100. Fortegnet til begge koeffisientene beholdes. Avrunding skjer bare i visningen.

## Segmentnivå

Stigningsjusteringen utføres per segment før aktivitetsmedian. En aktivitetsmedian korrigeres ikke med aktivitetens medianstigning når segmentene har ulik stigning. Historikkgrafen bruker fortsatt segmenter med stigning innenfor ±1,0 prosentpoeng.

Deretter beregnes observert, temperaturjustert, stigningsjustert og kombinert medianpuls per aktivitet på samme segmentutvalg. Månedsverdien er medianen av aktivitetsverdiene.

## Kvalifikasjon

Temperaturmodellen bruker de eksisterende kravene i `qualify_model()` og `validate_temperature_model()`.

Stigningsmodellen må ha kvalitet `MODERATE` eller `GOOD`, minst 10 aktivitetspar, bootstrap-intervall som ikke inneholder null, stabil retning, bestått kronologisk validering, tilstrekkelig stigningsspenn og ingen vesentlig ustabilitet fra segmentrekkefølge eller sensitivitetsanalyse. Segmentets stigning og 0 % må ligge innenfor modellens parede område, og avstanden til 0 % må dekkes av den største parede stigningsforskjellen.

Både temperaturmodellen og stigningsmodellen estimeres bare på det oppgitte modellvinduet, som standard 24 måneder frem til dagen før referansedagen. Valgt historikklengde kan laste flere segmenter for grafen, men eldre segmenter utenfor modellvinduet inngår ikke i stigningskoeffisienten eller i kvalifiseringen av stigningsmodellen.

Positiv stigning bruker kvalifisert motbakkemodell når den finnes. Negativ stigning bruker kvalifisert utforbakkemodell når den finnes. Samlet modell kan brukes som reserve bare når den selv er kvalifisert, dekker retningen, og analysen ikke viser vesentlig asymmetri. Vesentlig asymmetri er minst 2,0 slag per prosentpoeng mellom motbakke- og utforbakkekoeffisienten. Segmenter innenfor ±0,2 prosentpoeng regnes som praktisk talt flate, og stigningseffekten settes da til 0.

## Sikkerhetsgrenser

Temperaturjustering over 8 slag avvises som før. Stigningsjustering over 6 slag og samlet justering over 10 slag avvises. Grensene er operative heuristikker. Verdier klippes ikke. Begge bidrag kontrolleres før summering.

## Kombinert validering

Begge enkeltmodeller kan være godkjent uten at kombinasjonen er bedre. Aktivitetene deles kronologisk. Begge koeffisientene estimeres bare på treningsperioden. På de samme valideringsparene sammenlignes observert puls, bare temperaturjustering, bare stigningsjustering og kombinert justering. Parene velges uten puls, med samme hastighet og høyst 42 dagers avstand. Valideringsgrunnlaget må ha minst 5 °C temperaturspenn og 0,5 prosentpoeng stigningsspenn.

Automatisk kombinert visning krever minst 10 valideringspar. Kombinert justering godkjennes bare når median absolutt pulsforskjell er minst 0,5 slag lavere enn både ujustert puls og beste enkeltmodell. Ellers er status `COMBINED_VALIDATION_INSUFFICIENT_DATA`, `COMBINED_VALIDATION_NO_IMPROVEMENT` eller `SINGLE_MODEL_PREFERRED`. Når valideringspar finnes, rapporteres median absolutt pulsforskjell for alle fire alternativene også før godkjenning.

## Månedspunkt

Et kombinert månedspunkt vises bare med minst 3 justerte aktiviteter, minst 60 prosent aktivitetsdekning og minst 60 prosent segmentdekning. `matched_observed_median_hr` bruker de samme aktivitetene og segmentene som den kombinerte kurven. Måneder uten kvalifisert kombinert justering har null i det kombinerte feltet. Temperaturjusterte og kombinert justerte verdier blandes ikke i samme tidsserie.

Separate medianbidrag summeres ikke nødvendigvis til forskjellen mellom medianene, fordi månedstallene er medianer av aktivitetsverdier.
