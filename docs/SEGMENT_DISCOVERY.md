# Automatisk segmentgjenkjenning

Segmentbiblioteket finner geografiske delstrekninger som går igjen i flere løpeturer. Beregningene kjører lokalt. Et GPS-segment er en geografisk definert delstrekning. Det er ikke et best effort, en Garmin-runde eller et treningsintervall.

## Arkitektur

Modulen ligger i `backend/app/services/segments/` og gjenbruker GPS-forbehandling og geodesi fra `backend/app/services/routes/`.

- Tidsserier leses fra `activity_details.parquet`.
- Celler for kandidatsøk lagres i `segment_track_cells`.
- Segmenter, geometri, passeringer, relasjoner og jobbstatus har egne tabeller.
- Dashboardlasting kaller ikke segmentendepunktene.

Algoritmeversjon: `segment-v1`.

## Oppdagelse

1. GPS-spor renses med samme hopp- og gapregler som rutegjenkjenningen.
2. Sporet resamples hver 30. meter og legges i et 40 meters rutenett. Naboceller brukes når kandidater slås opp.
3. Felles korridorer finnes med seed-and-extend: et frøstrekk på minst 300 meter utvides så lenge minst tre aktiviteter på tre ulike dager følger strekket innen 40 meter.
4. Motbakker på minst 200 meter, 3 prosent og 10 høydemeter oppdages separat fra glattet høyde.
5. Nesten identiske segmenter slås sammen. En motbakke inne i et lengre strekk beholdes som undersegment.

Standarddistanser, inkludert 600 meter, opprettes bare når brukeren velger start og distanse. De genereres ikke fra hvert GPS-punkt. Start og slutt interpoleres langs GPS-sporet, slik at en forespurt distanse ikke mister punktene på hver side av grensen. Et nytt manuelt segment som allerede finnes, gjenbruker det lagrede segmentet.

## Passeringstid

Start og slutt er porter på tvers av løpsretningen. Kryssing interpoleres mellom gyldige GPS-punkter. Det interpoleres ikke over gap lengre enn 90 sekunder. Forløpt tid er standard. Pauser trekkes ikke fra. En aktivitet som starter midt i segmentet får ikke godkjent passeringstid.

Flere passeringer i samme aktivitet lagres hver for seg. Ny passering krever ny start etter at forrige er avsluttet.

## Kvalitet

Godkjenning krever minst 95 prosent dekning, 90 prosent sekvenssamsvar, høyst 5 prosent distanseavvik og sikker start og slutt. Manglende puls diskvalifiserer ikke tiden. Manglende måltall lagres som tom verdi, ikke som null.

Korte segmenter under 300 meter krever tettere GPS. Usikre korte tider rangeres ikke.

## API

- `GET /api/activities/{activity_id}/segments`
- `GET /api/activities/{activity_id}/comparable-segments`
- `GET /api/segments`
- `POST /api/segments`
- `POST /api/segments/preview`
- `GET /api/segments/{segment_id}`
- `GET /api/segments/{segment_id}/efforts`
- `GET /api/segments/{segment_id}/geometry`
- `GET /api/segments/{segment_id}/statistics`
- `PATCH /api/segments/{segment_id}`
- `POST /api/segments/discover`
- `GET /api/segments/discovery/status`
- `GET /api/segments/compare?effortIds=`
- `GET /api/segments/validation`
- `POST /api/segments/efforts/{effort_id}/reject`

Listeendepunktene returnerer ikke komplette GPS-spor.

`comparable-segments` tar med et segment bare når den åpne økten og minst én annen økt har passeringstid over nøyaktig segmentlengden. Passeringer uten den tiden utelates.

## Inkrementell oppdatering

Ny FIT-nedlasting matcher aktiviteten mot eksisterende segmenter. Full oppdagelse startes med `POST /api/segments/discover` og kan fortsette fra lagret fase. Brukernavn, favoritter og skjulte segmenter overlever ny oppdagelse når geometrien fortsatt matcher. Rapporterte feilpasseringer beholdes ved ny matching av samme aktivitet og passeringsnummer.

## Kjente begrensninger

- Utviklingsdatabasen har ikke gyldige GPS-spor, så historisk precision og recall kan ikke måles.
- Kartvisningen er en lokal SVG-projeksjon uten bakgrunnskart.
- Parquet-serien har ikke effektkolonne. Effekt på segmentet blir tom når målingen mangler.
- Automatiske standarddistanser fra hyppige startpunkter er ikke slått på. Brukeren oppretter dem eksplisitt.
## Målt ytelse

Målt 24. desember 2026.

Lokal database: 2200 aktiviteter, 5 med gyldig GPS. Oppdagelse tok 34,3 sekunder og fant 1 segment med 3 passeringer. De øvrige aktivitetene manglet koordinater, så dette er ikke en måling av 2500 GPS-spor.

Syntetisk måling med 80 spor:

- Førstegangsoppdagelse: 23,9 sekunder, 40 segmenter og 400 passeringer.
- Cachet segmentliste for aktivitet: median 1,7 ms, p95 1,9 ms.
- Segmentbibliotek med paginering: median 2,2 ms, p95 2,6 ms.
- Segmentdetaljer uten kartgeometri: median 0,6 ms, p95 0,8 ms.
- Matching av én ny aktivitet: median 137 ms.
- Toppminne: omtrent 242 MB.

Full førstegangsoppdagelse på 2500 GPS-aktiviteter er ikke målt i denne kjøringen. Oppslagene over er innenfor målene på den syntetiske mengden.
