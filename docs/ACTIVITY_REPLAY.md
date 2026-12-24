# Avspilling av løpetur

Avspillingen ligger på `/avspilling/{aktivitet}` og åpnes fra aktivitetsdetaljer, sammenligning, rute, segment og formutvikling.

## Arkitektur

Motoren ligger i frontend. Backend leverer eksisterende FIT-detaljer og rutegeometri. Avspillingen henter data én gang og gjør ingen API-kall per bilde eller ved seeking.

- `replayEngine.ts` styrer tilstand, hastighet, seeking og løkke med monoton klokke.
- `replayInterpolation.ts` slår opp tid, distanse og posisjon med binærsøk.
- `virtualPacer.ts` og `pacingStrategies.ts` lager virtuelle løpere uten puls, kadens eller effekt.
- Kartet bruker samme lokale projeksjon som segmentkartet. MapLibre er ikke et direkte avhengighet i appen.

## Moduser

- Felles tid: alle starter samtidig, og distanseforskjellen måles langs løpt distanse.
- Felles distanse: alle vises ved referansens distanse, og tidsforskjellen er passeringstid.
- Enkel aktivitet: én historisk økt.

Fortegnet for tidsledelse er `konkurrenttid - referansetid`. Positiv verdi betyr at referansen er raskere. 7B.4 bruker motsatt fortegn for tidsgevinst, og visningen bruker ordene foran og bak.

## Interpolering

Posisjon interpoleres bare når begge punkter har GPS og tidsgapet er høyst 5 sekunder. Ellers står markøren på siste kjente posisjon. Puls, kadens og effekt interpoleres ikke over slike gap. Ved gjentatt distanse brukes første passering.

Bevegelsestid er ikke et eget felt i aktivitets-API-et. Standard er forløpt tid. Avledet bevegelsestid vises bare som valg, og konkurransen bruker samme tidsgrunnlag for alle.

## Virtuelle konkurrenter

Fast tempo bruker `distanse / tid` med full presisjon. Halvmaraton er 21 097,5 m. 1:45:00 er 6300 sekunder. Negativ splitt med 1:45:00 og 2 minutter raskere andre halvdel gir 53:30 og 51:30. Historisk disponering skalerer tidligere passeringstider og merkes som simulering.

## Ytelse

Seek i fem serier med 20 000 punkter måles i enhetstesten. Kartmarkører og grafmarkør oppdateres uten å bygge geometri eller diagram på nytt. Nøkkeltall oppdateres omtrent åtte ganger i sekundet.

Målt 24. desember 2026 mot produksjonsbygg på `127.0.0.1:3000`, aktivitet `23340615979` med én historisk konkurrent og én virtuell konkurrent, Windows, innebygd nettleser:

- Seeking med lastede data: median 50 ms, p95 117 ms, 30 hopp.
- Endring av hastighet fra 30x til 10x: 13 ms til neste bilde, samme tid og distanse.
- Avspilling ved 30x i 3 sekunder: 17 bilder per sekund i måleløkken. Samme fane hadde 10 bilder per sekund i hvile, så 30 bilder per sekund kunne ikke bekreftes i dette nettlesermiljøet.
- Under avspilling ble det ikke gjort nye kall til `/api/`.

Enhetstestene dekker blant annet test A–F-matematikken, pause, hastighetsbytte, GPS-gap og virtuell konkurrent uten puls.

## Innstillinger

Hastighet, grafer, kartmodus, tidsgrunnlag og modus lagres i `localStorage`. GPS-spor lagres ikke der.

## Begrensninger

- Effekt finnes ikke i den lagrede FIT-serien og vises som strek.
- Referanserute projiserer distanse langs rutens geometri. Motsatt retning tilbys ikke som geografisk konkurranse uten egen dokumentasjon.
- Korte 600 m-passeringer arver GPS- og tidsoppløsningen i tidsserien.
- Bevegelsestid er avledet fra distanseøkning, ikke et Garmin-felt.
- Referanseruten følger distanse langs én geometri og avviser ikke automatisk motsatt løpsretning før brukeren velger original GPS.
- Oppsummeringen etter målgang er en kort norsk tekst, ikke en full segmentrapport.
- Seeking p95 lå rett over 100 ms i den målte nettleserøkten.
