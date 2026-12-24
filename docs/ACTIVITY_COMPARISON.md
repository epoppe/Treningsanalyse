# Sammenligning av to løpeturer

På aktivitetsdetaljsiden kan brukeren sammenligne den åpne løpeturen med én tidligere sammenlignbar økt. Sammenligningen åpnes med **Sammenlign** i listen over de tre mest sammenlignbare øktene. Lenken **Se** går fortsatt til den andre aktivitetens detaljside.

## Hva som vises

- Identitet for begge øktene: navn, dato, distanse og varighet.
- Tabell med lagrede aktivitetsverdier og differansen aktuell minus tidligere.
- Puls over tid og fart over tid, begge på forløpt tid fra hver aktivitets start.

Aktuell økt er blå og heltrukket. Tidligere økt er oransje og stiplet. Differansen fargelegges ikke automatisk.

## Data og enheter

- Sammenlignbare økter kommer fra eksisterende `GET /api/dashboard/comparable-sessions`. Matchingen er uendret.
- Lagrede aktivitetsverdier hentes med eksisterende `GET /api/activities?activity_ids=`.
- Tidsserier hentes med eksisterende `GET /api/activities/{id}/details`.
- FIT-fart og aktivitetens snittfart er lagret i m/s og vises som km/t.
- Lagret gjennomsnittstempo er sekunder per kilometer.
- Manglende verdier vises som tankestrek, ikke som null.

Tidsseriene sorteres, duplikate tidsstempler beholder første måling, og hopp over 5 sekunder tegnes ikke som sammenhengende linje. Den korteste økten strekkes ikke og fylles ikke ut.

## Lasting

Vanlig åpning av aktivitetsdetaljer henter ikke sammenligningsdata. FIT-detaljer for den aktuelle økten gjenbrukes. Bare den valgte sammenligningsøkten hentes, og React Query cacher nylig valgte økter.

## Avgrensning

Første versjon sammenligner nøyaktig to økter etter forløpt tid. Den søker ikke manuelt etter andre økter, sammenligner ikke etter distanse og synkroniserer ikke markør mellom grafene.
