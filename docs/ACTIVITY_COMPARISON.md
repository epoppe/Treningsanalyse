# Sammenligning av løpeturer

På aktivitetsdetaljsiden kan brukeren sammenligne den åpne løpeturen med én til fire andre løpeturer. Sammenligningen åpnes med **Sammenlign** i listen over de tre mest sammenlignbare øktene, eller med **Velg annen løpetur**. Lenken **Se** går fortsatt til den andre aktivitetens detaljside.

## Hva som vises

- Valgte økter med dato, navn, distanse og farge. Hver økt beholder fargen sin når en annen økt fjernes.
- Tabell med lagrede aktivitetsverdier. Ved to økter vises også differansen aktuell minus tidligere. Ved tre til fem økter vises én kolonne per økt, uten differansekolonner.
- Puls og fart for de valgte øktene.
- Valg mellom sammenligning etter forløpt tid og etter registrert distanse. Standard er distanse når distansedata finnes.
- Midlertidig skjuling av en økt i begge grafene. Skjuling fjerner ikke økten fra tabellen.

Fargene følger valgrekkefølgen, ikke hvilken økt som er referanse. Den åpne økten er blå og heltrukket. De øvrige øktene bruker oransje, grønn, lilla og rosa, med ulike linjestiler. Tabelldifferansen ved to økter er fortsatt aktuell minus tidligere, og fargelegges ikke automatisk.

## Referanse og differanser

Den åpne økten er referanse når sammenligningen åpnes. Brukeren kan velge en annen valgt økt som referanse med **Bruk som referanse** eller nedtrekkslisten. Merket **Referanse** vises på den valgte økten. Bytte av referanse beholder valgte økter og farger, og henter ikke data på nytt når tidsseriene allerede er lastet.

Visningen kan veksle mellom **Absolutte verdier** og **Differanser**. Differansevisningen lastes først når den åpnes. Den viser akkumulert tidsgevinst, pulsforskjell, tempoforskjell, effektivitetsforskjell, segmenttabell, oppsummering, halvdeler, datakvalitet og resultattabell.

Tidsgrunnlaget er forløpt tid fra hver aktivitets start. Bevegelsestid returneres ikke av aktivitets-API-et og brukes derfor ikke. Akkumulert tid summeres ikke fra avrundet tempo.

For distanse `d` er tidsgevinst `referansetid(d) - sammenligningstid(d)`. Positiv verdi betyr at sammenligningsøkten er raskere. Pulsforskjell og tempoforskjell er sammenligningsverdi minus referanseverdi. Negativ pulsforskjell betyr lavere puls. Negativ tempoforskjell betyr raskere tempo.

Puls kan glattes med 0, 50, 100, 250 eller 500 meter. Standard er 100 meter. Tempo beregnes fra tid og distanse i et vindu på minst 100 meter, også når pulsglettingen er slått av. Manglende puls, lange målehull og ugyldig tempo gir brudd. Manglende verdier erstattes ikke med null, og det interpoleres ikke over et brudd.

Effektivitet vises som meter per hjerteslag: `(1000 / tempo_sek_per_km) * 60 / puls`. Det er samme forhold som appens efficiency factor `fart_m/s / puls`, uttrykt per hjerteslag. Prosentforskjellen er `100 * (sammenligning / referanse - 1)`. Dette er ikke direkte målt løpsøkonomi eller VO2maks.

Segmentlengde kan være 250 m, 500 m, 1 km, 2 km eller 5 km. Standard er 1 km. Siste segment kan være kortere og merkes som ufullstendig. Klikk på et segment markerer intervallet i differansegrafene. En festet markør i grafen markerer samme segment i tabellen.

Oppsummeringen er deterministisk. Visningsterskler er puls ±2 bpm og tempo ±3 sekunder/km. Tersklene er ikke statistisk signifikans, og teksten konkluderer ikke med endret fysisk form.

Kvalitetskortet viser felles distanse, sammenlignet andel, pulsdekning, temperatur, høydemeter, høydeprofil, pausetid og aktivitetstype når verdiene finnes. Manglende temperatur eller høyde vises som ukjent. Rutelikhet beregnes ikke. Kortet sier: «Rutelikhet er ikke verifisert.»

Resultattabellen kan bruke parvis felles distanse eller samme felles distanse for alle øktene. Rangering på tvers av økter bruker samme felles distanse. Markert verdi er den høyeste eller laveste observerte verdien, ikke nødvendigvis den beste fysiologiske prestasjonen.

Manuelt valgte økter er ikke automatisk dokumentert som sammenlignbare. Matchingen og percentilen er uendret. Når minst én økt er valgt manuelt, vises: «Manuelt valgte økter kan ha ulik rute, intensitet og treningsformål. Forskjellene bør tolkes i lys av dette.»

## Data og enheter

- Sammenlignbare økter kommer fra eksisterende `GET /api/dashboard/comparable-sessions`. Matchingen er uendret.
- Fanen Sammenlign viser også segmenter fra den åpne økten som andre økter har passert med nøyaktig samme lengde. Listen kommer fra `GET /api/activities/{activity_id}/comparable-segments`. Passeringer som ikke dekker hele segmentlengden, er ikke med. Rangeringen går fra raskeste til tregeste tid over den faste lengden.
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

Sammenligningen gjelder minst to og høyst fem økter. Den viser ikke GPS-kart og justerer ikke ruter geografisk. Differansene beregnes lokalt fra allerede hentede aktivitetsverdier og FIT-serier. Vanlig åpning av dashbord eller aktivitetsdetaljer gjør ingen ekstra kall for differansevisningen.

## Ytelse

Målt 24. desember 2026 på denne utviklingsmaskinen: Linux, 4 CPU-kjerner, Node v22.24.0. Beregningene ble kompilert med TypeScript og kjørt i Node, med fem aktiviteter og 20 000 punkter hver, omtrent 60 km felles distanse.

- Differanseberegning, inkludert distansespor, glatting, fire par, segmenter, oppsummering og kvalitet: median 71,5 ms (krav under 200 ms).
- Bytte av referanse med ferdig beregnede spor og glattede serier: median 16,5 ms (krav under 300 ms).
- Endring av segmentlengde: median 7,2 ms (krav under 150 ms).

Samme datasett i Jest med jsdom hadde høyere median, omtrent 224 ms for hele differanseberegningen, fordi testkjøreren legger på overhead. Nettleseren bruker den kompilerte koden. Hover oppdaterer bare markøren og bygger ikke differansene på nytt.

Kjente begrensninger i denne leveransen:

- Bare aktiviteter med lagrede FIT-detaljer kan vises i puls- og fartsgrafene. Uten FIT-data vises lagrede aktivitetsverdier i tabellen når de finnes.
- Mølleløp kan velges manuelt fordi løpefilteret følger eksisterende klassifisering med mølle inkludert. Den automatiske matchingen er fortsatt uten mølle.
- Bevegelsestid inngår ikke i differansene, fordi tidsseriene bare har forløpt tid.
- Kortet **Samme løperute** på aktivitetsdetaljsiden kan sende valgte historiske gjennomføringer inn i den samme sammenligningen. Rutelikhet kommer fra GPS-sammenligningen beskrevet i `docs/ROUTE_MATCHING.md`. Lik distanse alene betyr ikke samme rute.
- Lagret decoupling vises bare som per-økt-kontekst. Den brukes ikke som bevis for forskjellen mellom øktene.
- Lavere puls eller høyere effektivitet kan ikke alene tolkes som bedre form.
