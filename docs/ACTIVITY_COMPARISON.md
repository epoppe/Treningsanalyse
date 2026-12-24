# Sammenligning av to løpeturer

På aktivitetsdetaljsiden kan brukeren sammenligne den åpne løpeturen med én tidligere sammenlignbar økt. Sammenligningen åpnes med **Sammenlign** i listen over de tre mest sammenlignbare øktene. Lenken **Se** går fortsatt til den andre aktivitetens detaljside.

## Hva som vises

- Identitet for begge øktene: navn, dato, distanse og varighet.
- Tabell med lagrede aktivitetsverdier og differansen aktuell minus tidligere.
- Puls og fart for begge øktene.
- Valg mellom sammenligning etter forløpt tid og etter registrert distanse. Standard er tid.

Aktuell økt er blå og heltrukket. Tidligere økt er oransje og stiplet. Differansen fargelegges ikke automatisk.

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
- Tilbakegang over 5 meter regnes som et større brudd. Serien stopper ved siste gyldige måling før bruddet.
- Tidsmessige målehull over 5 sekunder bryter linjen også når x-aksen er distanse.
- Første gyldige distansemåling antas ikke å være 0 meter.

Distansevalg er bare tilgjengelig når begge økter har en distanseserie som går fremover. Ellers forblir tidssammenligningen tilgjengelig.

## Markør, zoom og oppslag

Puls- og fartsgrafen deler markør og synlig x-intervall. Y-aksene er uavhengige. Aksebytte, zoom og markør bruker allerede innlastede data og henter ikke på nytt.

Nærmeste målepunkt slås opp med binærsøk på en ferdig sortert nøkkelliste. I tidsmodus må punktet ligge innenfor 2 sekunder. I distansemodus må punktet ligge innenfor 25 meter. Utenfor toleransen vises tankestrek. Det interpoleres ikke. Markøren oppdateres med Plotly-relayout, slik at linjene ikke bygges på nytt ved hover. Like zoom-intervaller ignoreres, slik at grafene ikke sender relayout til hverandre i ring.

## Lasting

Vanlig åpning av aktivitetsdetaljer henter ikke sammenligningsdata. FIT-detaljer for den aktuelle økten gjenbrukes. Bare den valgte sammenligningsøkten hentes, og React Query cacher nylig valgte økter.

## Avgrensning

Sammenligningen gjelder nøyaktig to økter. Den søker ikke manuelt etter andre økter, viser ikke GPS-kart og justerer ikke ruter geografisk.
