# Historisk formutvikling

Modellversjon: `performance-history-v1`.

## Arkitektur

Formutvikling orkestrerer eksisterende datakilder. Den innfører ikke nye modeller for personlig puls, temperatur, stigning, løpsøkonomi eller cardiac drift.

- GPS-observasjoner kommer fra godkjente, ikke avviste passeringer i segmentbiblioteket (`segment-v1`).
- Modellestimert hastighet og puls bruker lagrede stabile løpsvinduer (`steady-run-v3`) og lokal interpolasjon innenfor observert område.
- Direkte hastighet ved fast puls og puls ved fast hastighet bruker de samme toleransene som de personlige analysene, utvidet til konfigurerbar ±3 bpm og ±0,2 km/t.
- Efficiency factor gjenbruker forholdet `fart_m/s / puls`, vist som meter per hjerteslag.
- Cardiac drift forblir et aktivitetsinternt måltall og vises ikke som durability.

API ligger under `/api/analysis/performance/`. Siden `/formutvikling` laster faner ved behov. Dashboardet kaller ikke disse endepunktene.

## Observasjoner

En observasjon er enten en segmentpassering eller et stabilt løpsvindu. Direkte verdier er merket `observed`. Interpolerte verdier er merket `modeled`. Manglende verdier returneres som `null`, ikke som null.

Geografisk sammenligning krever godkjent segmentpassering. Rutetilhørighet brukes bare når medlemskapet er sikkert og ikke ekskludert.

## Kvalitetsfiltrering

Pulsbasert analyse krever puls, pulsdekning minst 90 %, GPS-dekning minst 90 % for segmentpasseringer, gyldig hastighet og at passeringen ikke ligger i de første 10 minuttene. Eksklusjonsårsaker telles. Korte segmenter kan fortsatt brukes til tidsanalyse uten puls.

## Beregning

Direkte metode tar observasjoner innenfor toleransen, lager én median per aktivitet og segment, og sammenligner perioder. Når begge perioder har felles segmenter, får hvert segment lik vekt.

Modellmetoden interpolerer bare når målet ligger innenfor aktivitetens observerte puls- eller hastighetsområde, og bare når området spenner minst 4 enheter. Hastighetsmodellen inverteres ikke for å lage pulsestimat.

Endring i hastighet:

`100 * (nå / referanse - 1)`

Tempoendring vises i sekunder per kilometer.

## Usikkerhet og klassifisering

Uavhengig enhet er aktivitetsdag. Under 4 dager er grunnlaget utilstrekkelig. 4–7 dager gir lav sikkerhet, 8–19 moderat og 20 eller flere kan gi høy sikkerhet, dersom overlapp, temperatur og variasjon også holder.

95 %-intervall beregnes med bootstrap over aktivitetsdager når minst fire dager finnes.

Klassifisering skiller praktisk endring fra usikkerhet. Et bredt intervall rundt null blir `UNCERTAIN`. Standard visningsterskler er 1,5 % hastighet, 2 bpm og 2 % effektivitet.

## Durability og motbakker

Durability grupperer segmentpasseringer etter distanse eller tid før segmentet. Oppvarming brukes ikke som referanse. Sammenligning av tidlig og sen passering i samme aktivitet holdes adskilt fra historisk endring og fra cardiac drift. Hvis lavere tidligere intensitet kan forklare bedre sen prestasjon, flagges dette.

Motbakker krever minst 10 m høydegevinst. VAM er høydemeter per time og sammenlignes innenfor samme bakke eller stigningsklasse.

## Distanser

Standarddistanser, inkludert 600 m, hentes fra geografiske segmenter med lengde innenfor 3 %. Varighetskurvens 600 sekunder brukes ikke. Starttype settes til ukjent når den ikke kan fastslås.

## Perioder og trend

Standard er siste 90 dager mot foregående 90 dager, regnet fra lokal analysedato i `Europe/Oslo`. Rullerende median er kausal: et punkt bruker bare observasjoner til og med den datoen. Hull over 45 dager vises som brudd.

## Historisk topp

Topperiode søkes i rullerende vinduer på 90 dager og krever minst fire aktivitetsdager. Median brukes, slik at ett ekstremresultat ikke alene setter nivået. Overlappende vinduer nær beste nivå slås sammen. Resultatet er dokumentert nivå, ikke sikker fysiologisk toppform.

## Cache

Svar caches i prosessminnet i fem minutter. Nøkkelen inneholder modellversjon, datafingeravtrykk, filtre og perioder. Fingeravtrykket endres når antall segmentpasseringer eller aktiviteter endres. `invalidate_performance_cache()` tømmer cachen.

## Ytelse

Målt 24. desember 2026 mot den lokale SQLite-databasen med 9 segmentpasseringer:

- Første oversiktskall: 13 ms.
- Cachet oversiktskall: 5 ms.
- Cachet enkeltkall for fast puls: 9 ms.
- Observasjonsliste: 7 ms.

Dette er ikke en måling på 2500 aktiviteter. Dashboardet kaller ikke formutviklings-API-et.

Validering kjøres med `backend/.venv/bin/python backend/scripts/validate_performance_history.py`.

## Kjente begrensninger

- Uten puls på segmentpasseringer blir pulsbasert analyse utilstrekkelig.
- Historiske pulssoner lagres ikke, så intensitetsprofilen bruker absolutt puls.
- Sensorbytte kan ikke alltid identifiseres.
- Starttype for korte distanser er ofte ukjent.
- Lokal database på utviklingsmiljøet kan mangle nok godkjente passeringer med puls til historisk validering.
