# GPS-basert rutegjenkjenning

Rutegjenkjenningen finner tidligere løpeturer som følger samme geografiske rute. Beregningene kjører lokalt i backend. Frontend viser ferdig beregnede resultater.

## Arkitektur

Den eksisterende ruteanalysen er videreført, ikke erstattet av en parallell løsning.

- GPS-spor leses fra `activity_details.parquet`.
- Fingeravtrykk lagres i `activity_route_fingerprints`.
- Parvise treff caches i `activity_route_matches`.
- Grupper, medlemskap, manuelle korrigeringer og jobbstatus har egne tabeller.
- `RouteAnalysisService` er fasade for eldre endepunkter og MCP.
- Nye endepunkter ligger under `/api/activities/{id}/route-matches` og `/api/routes`.

Modulen ligger i `backend/app/services/routes/`.

## GPS-forbehandling

Punktene sorteres kronologisk. Duplikate tidsstempler beholder første måling. Ugyldige koordinater og `0,0` fjernes. Hopp over 300 meter, eller hopp over 80 meter på høyst 8 sekunder med fart over 12 m/s, bryter sporet. Tidsgap over 90 sekunder bryter sporet. Det interpoleres ikke over brudd.

Avstander beregnes med haversine i meter. Sporet resamples hver 50. meter for matching og forenkles med Douglas–Peucker og 10 meters toleranse. Originale parquet-rader endres ikke. Kildehash identifiserer endret GPS-spor.

Minimum for matching er 20 gyldige punkter og 300 meter. Korte løp på 600 og 1000 meter kan analyseres. Dårlig kvalitet senker kvalitetsmerket, men forkaster ikke sporet automatisk når minimumskravene er oppfylt.

## Kandidatsøk og matching

Full sammenligning av alle par gjøres ikke. SQLite R-tre og geografisk avgrensning finner kandidater. Avstandsfilteret er 15 prosent, og 10 prosent for løp under 1500 meter. Flere runder kan fortsatt bli kandidater. Høyst 40 nærmeste kandidater sammenlignes detaljert. Representanten for hver geografisk aktuell rutegruppe sammenlignes i tillegg, slik at en mye brukt rute ikke deles når den har flere enn 40 tidligere gjennomføringer.

Når samme retning allerede har høy rekkefølge og dekning, hoppes motsatt retning over. Motsatt retning beregnes fortsatt når fremover-sammenligningen ikke er sterk.

Likheten kombinerer:

- gjensidig geografisk dekning innen 30 og 50 meter, målt mot linjesegmenter
- median og høyere avvikspersentiler
- monoton rekkefølge
- distanselikhet
- start og slutt når ruten ikke er rundløype

Score er 0–100. Samme rute krever minst 95 og egne minimumskrav til dekning, rekkefølge og distanse. Dekning under 70 prosent kan ikke bli samme rute. Motsatt retning kan være geografisk samme rute, men er ikke sikker for rangering. To runder mot én runde klassifiseres som flere runder.

Kategoriene er samme rute, svært lik, lignende, delvis overlapp og forskjellig. Scoren er geometrisk likhet, ikke sannsynlighet.

## Grupper og statistikk

En aktivitet blir med i en gruppe bare når den matcher gruppens representative aktivitet. Likhet mellom A og B og mellom B og C slår ikke sammen A og C. Rute-id er stabil. Brukernavn og manuell ekskludering overlever reindeksering.

Rangering bruker forløpt tid når den finnes, ellers registrert varighet. Bare sikre treff med samme retning og distanse innen 5 prosent av typisk rutedistanse inngår. Antall aktiviteter i beregningen vises.

## API

- `GET /api/activities/{activity_id}/route-matches`
- `GET /api/activities/{activity_id}/route-geometry`
- `GET /api/routes`
- `GET /api/routes/{route_id}`
- `GET /api/routes/{route_id}/activities`
- `GET /api/routes/{route_id}/statistics`
- `GET /api/routes/index/status`
- `POST /api/routes/index/rebuild`
- `PATCH /api/routes/{route_id}`
- `POST /api/routes/{route_id}/membership`
- `POST /api/routes/merge`

Tabellendepunktene returnerer ikke komplette GPS-spor. Kartgeometri hentes separat fra det grove, resamplede sporet, ikke fra rå GPS-punkter. Dashboardlasting kaller ikke ruteendepunktene.

## Indeksering

Ny FIT-nedlasting indekserer den ene aktiviteten. Full reindeksering startes med `POST /api/routes/index/rebuild` og kjører i bakgrunnen. Oppstart og dashboard starter ikke full reindeksering. Uendrede spor hoppes over ved hjelp av kildehash og algoritmeversjon `route-match-v2`.

`GET /api/activities/{id}/route-matches` leser lagrede treff. Den kjører ikke detaljert matching. Hvis sporet ikke er indeksert, svarer endepunktet `not_indexed` eller `missing_gps`. Avbrutt indeksering fortsetter etter siste lagrede aktivitets-id.

Tette områder begrenses først til 40 nærmeste kandidater. Aktivitetssiden viser også øvrige medlemmer av samme rutegruppe, slik at historikken ikke stopper ved kandidattaket.

Lokal kontroll: `.venv/bin/python scripts/route_validation_report.py` fra `backend/`.

## Ytelse

Målt 24. desember 2026 på syntetiske 8 km-spor, 2500 aktiviteter fordelt på 20 ruter. Nedlasting fra Garmin er ikke med.

- Førstegangsindeksering: 605 sekunder, 10,09 minutter, 242 ms per aktivitet.
- Cachet oppslag av rutetreff: median 26,8 ms, p95 29,3 ms, 18 databasekall.
- Rutestatistikk: median 4,0 ms, p95 4,2 ms.
- Matching av én ny aktivitet: median 180 ms, p95 212 ms, 41 kandidater og 41 detaljerte sammenligninger.
- Toppminne under indeksering: omtrent 519 MB.
- Identifiserte ruter i målingen: 20. Gyldige GPS-spor: 2500. Feil: 0.

Oppslag og enkeltmatching er innenfor målene. Førstegangsindekseringen lå 0,09 minutter over målet på 10 minutter. Målingen er én kjøring, ikke et p95 over flere indekseringer.

Tette områder lastes med R-tre og avgrensning. Bare skalarfelter leses før de 40 nærmeste kandidatene hentes med geometri. Grupperepresentanten sammenlignes alltid når den er geografisk aktuell.

## Lokal GPS-dekning

Utviklingsdatabasen 24. desember 2026 hadde 2200 aktiviteter, alle registrert som løping. Ingen hadde gyldige bredde- eller lengdegrader. Parquet-filen hadde 6605 rader for fem aktiviteter, og alle koordinater var tomme. Garmin-legitimasjonen i miljøet er en plassholder, så historisk FIT-backfill ble ikke kjørt.

Uten reelle GPS-spor kan ikke precision eller recall mot et uavhengig merket fasitgrunnlag rapporteres.

## Kjente begrensninger

- Kartvisningen er en lokal SVG-projeksjon uten bakgrunnskart, fordi applikasjonen ikke har et kartbibliotek og GPS-spor ikke skal sendes til eksterne karttjenester.
- Høyde brukes bare som varsel og endrer ikke likhetsscoren når data mangler.
- Bevegelsestid vises ikke som rangeringsgrunnlag. Rangering bruker forløpt tid når feltet er lagret.
- Detaljert sammenligning begrenses til 40 nærmeste kandidater pluss aktuelle grupperepresentanter.
- Delstrekninger identifiseres ikke. Det hører til 7B.6.
