# Sammenligning av løpeturer

På aktivitetsdetaljsiden kan brukeren sammenligne den åpne løpeturen med én til fire andre løpeturer. Sammenligningen åpnes med **Sammenlign** i listen over de tre mest sammenlignbare øktene, eller med **Velg annen løpetur**. Lenken **Se** går fortsatt til den andre aktivitetens detaljside.

## Hva som vises

- Valgte økter med dato, navn, distanse og farge. Hver økt beholder fargen sin når en annen økt fjernes.
- Tabell med lagrede aktivitetsverdier. Ved to økter vises også differansen aktuell minus tidligere. Ved tre til fem økter vises én kolonne per økt, uten differansekolonner.
- Puls og fart for de valgte øktene.
- Valg mellom sammenligning etter forløpt tid og etter registrert distanse. Standard er tid.
- Midlertidig skjuling av en økt i begge grafene. Skjuling fjerner ikke økten fra tabellen.

Referanseøkten er blå og heltrukket. De øvrige øktene bruker oransje, grønn, lilla og rosa, med ulike linjestiler. Differansen fargelegges ikke automatisk.

Manuelt valgte økter er ikke automatisk dokumentert som sammenlignbare. Matchingen og percentilen er uendret. Når minst én økt er valgt manuelt, vises: «Manuelt valgte økter kan ha ulik rute, intensitet og treningsformål. Forskjellene bør tolkes i lys av dette.»

## Data og enheter

- Sammenlignbare økter kommer fra eksisterende `GET /api/dashboard/comparable-sessions`. Matchingen er uendret.
- Lagrede aktivitetsverdier hentes med eksisterende `GET /api/activities?activity_ids=`.
- Tidsserier hentes med eksisterende `GET /api/activities/{id}/details`.
- FIT-fart og aktivitetens snittfart er lagret i m/s og vises som km/t.
- FIT-distanse er registrert kumulativ distanse i meter og vises som kilometer. Distanse beregnes ikke fra fart eller GPS.
- Lagret gjennomsnittstempo er sekunder per kilometer.
- Manglende verdier vises som tankestrek, ikke som null.

## Tidsserie og distanseserie

Tidsseriene sorteres kronologisk. Duplikate tidsstempler beholder første måling. Hopp over 5 sekunder tegnes ikke som sammenhengende linje. Den korteste økten strekkes ikke og fylles ikke ut.

Distanseserien beholder kronologisk rekkefølge og sorteres ikke etter distanse.

- Gyldig distanse på 0 meter beholdes.
- Manglende, negative og ikke-endelige distanser utelates fra distansegrafen.
- Ved gjentatt distanse, typisk under stopp, brukes første måling ved den distansen. Senere målinger på samme distanse tegnes ikke, slik at pulsfallet i pausen ikke vises som utvikling over løpt strekning.
- Tilbakegang på høyst 5 meter regnes som målestøy. Den plottede distansen flyttes ikke bakover, og målingen behandles som gjentatt distanse.
- Tilbakegang over 5 meter regnes som et større brudd. Serien stopper ved siste gyldige måling før bruddet. En synlig økt med brukbar, men avkuttet distanseserie får en egen forklaring i distansemodus.
- Tidsmessige målehull over 5 sekunder bryter linjen også når x-aksen er distanse.
- Første gyldige distansemåling antas ikke å være 0 meter.

Distansevalg er tilgjengelig når referanseøkten og minst én synlig sammenligningsøkt har en distanseserie som går fremover. Økter uten tilstrekkelig distanse utelates fra distansegrafene og blir værende i tabellen. Hvis færre enn to synlige økter har gyldig distanse, brukes tidssammenligning.

## Markør, zoom og oppslag

Puls- og fartsgrafen deler markør og synlig x-intervall. Y-aksene er uavhengige. Aksebytte, zoom og markør bruker allerede innlastede data og henter ikke på nytt.

Nærmeste målepunkt slås opp med binærsøk på en ferdig sortert nøkkelliste. I tidsmodus må punktet ligge innenfor 2 sekunder. I distansemodus må punktet ligge innenfor 25 meter. Utenfor toleransen vises tankestrek. Det interpoleres ikke. Markøren oppdateres med Plotly-relayout, slik at linjene ikke bygges på nytt ved hover. Like zoom-intervaller ignoreres, slik at grafene ikke sender relayout til hverandre i ring.

## Lasting

Vanlig åpning av aktivitetsdetaljer henter ikke sammenligningsdata. FIT-detaljer for den aktuelle økten gjenbrukes. Bare nyvalgte sammenligningsøkter hentes, og React Query cacher nylig valgte økter. Detaljkall begrenses til to om gangen.

Aktivitetsvelgeren søker med `GET /api/activities` og sidestørrelse 25. Valgfrie filtre for navn, dato, distanse og løpeaktiviteter brukes før paginering. Hurtigvalget «Omtrent samme distanse» bruker ±10 % av referanseøktens registrerte distanse. Tekstsøk ventes omtrent 300 ms, og eldre søkesvar overskriver ikke nyere resultater. Søket henter ikke FIT-tidsserier. Løpefilteret følger eksisterende klassifisering og tar med mølleløp, slik at de kan velges manuelt. «Vis flere» er deaktivert mens en side lastes eller etter en feilet side. Neste side hentes fra siste vellykkede side, og «Prøv igjen» gjentar den feilede siden uten å hoppe over aktiviteter.

## Avgrensning

Sammenligningen gjelder minst to og høyst fem økter. Den viser ikke GPS-kart og justerer ikke ruter geografisk. Differanseanalyse for flere enn to økter er ikke med.

Kjente begrensninger i denne leveransen:

- Bare aktiviteter med lagrede FIT-detaljer kan vises i puls- og fartsgrafene. Uten FIT-data vises lagrede aktivitetsverdier i tabellen når de finnes.
- Mølleløp kan velges manuelt fordi løpefilteret følger eksisterende klassifisering med mølle inkludert. Den automatiske matchingen er fortsatt uten mølle.
