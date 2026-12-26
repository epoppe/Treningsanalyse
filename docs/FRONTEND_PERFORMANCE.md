# Frontend-ytelse (7B.14)

Målingene er faktiske lokale kall mot `127.0.0.1`. Personlige helsedetaljer er ikke gjengitt.

## Baseline før endring

HEAD: `49fb8c7f2e43553d7997f841c8a936817acc0d33`.

Rekordsiden startet 13 rekordrelaterte kall. Under samtidig last:

| Kall | Resultat |
| --- | --- |
| `/api/records/overview` | tidsavbrudd etter 60 s |
| `/api/records/distances?period=ALL_TIME` | 200, 23 216 byte, 119,3 ms |
| `/api/records/durations?period=ALL_TIME` | tidsavbrudd etter 60 s |
| `/api/records/heart-rate?period=ALL_TIME` | tidsavbrudd etter 60 s |
| `/api/records/durability?period=ALL_TIME` | 200, 17 157 byte, 24 734,2 ms |
| `/api/records/segments?period=ALL_TIME` | 200, 109 495 byte, 10 964,5 ms |
| `/api/records/age` | 200, 332 byte, 161,4 ms |
| `/api/records/milestones` | 200, 3 414 byte, 113,9 ms |
| `/api/records/review` | 200, 162 909 byte, 15 913,9 ms |
| `/api/records/dist_5000/history` | 200, 219 349 byte, 6 541,5 ms |
| `/api/records/dist_5000/ranking?...` | 200, 19 696 byte, 5 847,4 ms |
| `/api/records/matrix?by=year` | 200, 10 787 byte, 21 862,5 ms |
| `/api/records/index/status` | 200, 70 byte, 362,7 ms |

Vellykkede baseline-kall summerte 566 425 byte. Oversikt, tidsperioder og puls fullførte ikke innen 60 sekunder mens backend var opptatt.

Aktivitet:

| Kall | Resultat |
| --- | --- |
| `/api/activities/278014698/details` | 200, 276 804 byte, 524,9 ms |
| `/api/activities?activity_ids=278014698` | 200, 808 byte, 130,2 ms |

`/api/dashboard/today` ble målt til over 30 s uten svar i én probe, og tidligere økter har vist om lag 200 s. Den synkrone arbeideren kan da blokkere andre kall.

Initial JavaScript-størrelse før endring ble ikke lagret fra det forrige produksjonsbygget.

## Etter endring

Etter omstart, uten samtidig dashboard-last:

| Kall | Resultat |
| --- | --- |
| `/api/records/overview` | 200, 919 byte, 255,8 ms |
| `/api/records/distances?period=ALL_TIME` | 200, 23 216 byte, 90,2 ms |
| `/api/records/index/status` | 200, 70 byte, 28,4 ms |
| detaljserie | 200, 276 804 byte, 52,1 ms |
| aktivitetssammendrag | 200, 808 byte, 27,9 ms |
| rangering med `period=LAST_365_DAYS` | 200, 16 624 byte, 39,5 ms |

I nettleseren på `/rekorder` ble bare tre rekordkall fullført før en distanse ble valgt: oversikt, distanser og indeksstatus. Historikk og rangering startet først etter valg.

På `/activities/278014698` ble sammendrag, kartgeometri, klassifisering og prestasjoner hentet. `/details` ble først kalt etter at fanen Grafer ble åpnet.

## Produksjonsbygg etter endring

Tallene under er 7B.14-bygget. 7B.15-bygget er dokumentert i `docs/END_TO_END_PERFORMANCE.md`.

| Rute | First Load JS |
| --- | --- |
| `/` | 136 kB |
| `/rekorder` | 135 kB |
| `/activities/[id]` | 289 kB |
| `/analyse` | 367 kB |
| `/formutvikling` | 238 kB |
| `/segmenter` | 130 kB |

Delt first load er 88,4 kB.

## 7B.15

Etter dynamisk lasting av tunge analysepaneler og `DevelopmentTimeline` ble `/analyse` målt til 137 kB First Load JS. Forsiden `/` ble 150 kB. Initial Analyse-visning hentet catalog, timeseries og development. Periodesammenligning ble hentet først da panelet ble åpnet.

## Cache-strategi

React Query eier serverdata. Aktivitetssammendrag og detaljserie har egne nøkler, slik at fanebytte gjenbruker cache. Rekordstatus poller hvert 4. sekund bare ved `PENDING` eller `RUNNING`, og ikke i skjult fane. Når en jobb går fra aktiv til avsluttet, invalideres rekorddata én gang.

## Nettleser og mobil

Kontrollert i nettleser:

- 1440×900: rekorder, aktivitet, analyse/datakvalitet
- 1280×800: aktivitet uten horisontal overflow
- 1024×768: rekorder uten horisontal overflow
- 390×844: aktivitet uten horisontal overflow
- 375×812: rekorder uten horisontal overflow, gruppert Mer-meny

Forsiden ble ikke ferdig lastet i nettleseren mens `/api/dashboard/today` sto åpen.

## Akseptanse

- Rekordoversikt: 3 initiale rekordkall i standardvisning etter endring.
- Ingen kontinuerlig polling uten aktiv jobb.
- Aktivitetsside: ingen full tidsserie før Grafer/Sammenlign.
- Rekordarkiv: 13 → 3 initiale kall, 76,9 % reduksjon i antall initiale rekordforespørsler.
- Mobil 375: ingen horisontal overflow på hele siden.
