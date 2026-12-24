# Validering av personlig rekordarkiv

Valideringen bruker den lokale databasen `backend/data/treningsanalyse.db`. Originale aktivitetsdata er ikke overskrevet.

Kjørbar rapport uten ny full historikkgjennomgang:

```bash
cd backend
PYTHONPATH=. .venv/bin/python scripts/validate_personal_records.py --report-only
```

Full historisk analyse:

```bash
PYTHONPATH=. .venv/bin/python scripts/validate_personal_records.py
```

## Historisk arkiv 24. desember 2026

| Måling | Verdi |
| --- | --- |
| Aktiviteter totalt | 1761 |
| Løpeaktiviteter | 1137 |
| Behandlede løpeaktiviteter | 1137 |
| COMPLETE | 896 |
| INCOMPLETE | 241 |
| Kandidater | 37356 |
| AUTO_ACCEPTED | 13750 |
| REVIEW_REQUIRED | 23447 |
| REJECTED | 159 |
| Historikkrader | 754 |
| NEW_ALL_TIME_RECORD | 288 |
| Dashboard-synlige historiske varsler | 0 |
| Segmentpasseringer i databasen | 0 |
| Rutekandidater | 468 |
| Databasefil | 769855488 byte |

Kategorifordeling: distanse 8470, tidsvindu 13653, pulsgrense 11340, avslutning 2353, utholdenhet 890, rute 468, lav puls 182. Segment- og motbakkekandidater mangler fordi `segment_efforts` er tom.

## Godkjente distanserekorder

Bare `AUTO_ACCEPTED` og `VERIFIED` vises som personlig rekord.

| Distanse | Tid | Aktivitet | Dato | Intervall |
| --- | --- | --- | --- | --- |
| 1000 m | 211,57 s | 278014698 | 2013-02-26 | 4240–5240 m |
| 5000 m | 1317,12 s | 725325623 | 2015-03-21 | 4142–9142 m |
| 10000 m | 2737,65 s | 741713766 | 2015-04-09 | 60–10060 m |

600 m har 0 godkjente kandidater og 668 til kontroll. Raskeste kontrollkandidat er 79,31 s fra tredemølleaktivitet 8586152797 og vises ikke som personlig rekord.

Halvmaraton har 0 godkjente kandidater. Én kandidat, 8339,59 s fra aktivitet 157879283, ligger til kontroll med `GPS_JUMP`, `MISSING_DISTANCE_POINT` og `PAUSE_DETECTED`.

Garmin-rapporterte personlige rekorder er ikke importert, så avvik mot Garmin kan ikke måles i dette arkivet.

## Ytelse målt 24. desember 2026

Målingene er HTTP mot lokal backend etter indeksering.

| Kall | Første kall | Cachet p50 |
| --- | --- | --- |
| `/api/records/overview` | 255 ms | 25 ms |
| `/api/records/distances` | 140 ms | 43 ms |
| `/api/records/dist_5000/ranking?limit=25` | 45 ms | 46 ms |
| `/api/records/dist_5000/history` | 222 ms | 246 ms |
| `/api/activities/725325623/achievements` | 1233 ms | ikke cachet |
| Ny behandling av aktivitet 725325623 | 2842 ms | – |
| Ekstraksjon av aktivitet 23340615979 | 3117 ms | – |

Cachet oversikt og distansetabell ligger under målene 150 ms og 200 ms. Første ukachede oversikt lå på 255 ms. Historikk for 5 km lå rundt 246 ms, under 300 ms. Ekstraksjon av én lang aktivitet lå like over 3 sekunder.

`/api/dashboard/today` svarte 500 fordi tabellen `recommendation_records` mangler i den lokale databasen. Det er utenfor rekordarkivet. Rekordoversikten utløser ikke ny historisk analyse.

## Tester

`backend/tests/test_personal_records.py` kjørte 16 tester, alle OK. De dekker matematikk-testene A–F, interpolasjon mellom målepunkter, pulsgrense, pause, alder, første resultat, ny rekord, idempotent reprosessering, avvisning, historisk backfill uten dashboardvarsler, like tider og at modelljusterte kategorier ikke overskriver observerte rekorder.

## Kjente begrensninger

- Korte GPS-distanser til og med 800 m sendes til kontroll.
- Tredemølle sendes til kontroll og blir ikke automatisk utendørsrekord.
- Fødselsdato mangler, så aldersfanen ber om registrering.
- Age Grading er ikke aktivert.
- Modelljusterte rekorder er utilgjengelige før 7B.9 er validert.
- Segmentrekorder krever lagrede segmentpasseringer.
- Detaljvisningen lenker til aktivitet og avspilling, og tegner ikke eget kart i rekordkortet.
