# Tid mellom kvalitetsøkter og løpsfart ved samme puls

`GET /api/analysis/personal/quality-session-spacing` er en individuell og eksplorativ analyse. Den undersøker om lengre tid siden forrige kvalitetsøkt historisk har falt sammen med høyere eller lavere observert løpsfart ved 150 bpm under neste kvalitetsøkt. Tid mellom økter er klokketid, ikke målt fysiologisk restitusjon. Analysen gir ingen anbefalt hviletid og rangerer ikke intervallene.

## Kvalitetsøkt

Første versjon bruker bare økttypene `threshold` og `vo2_intervals`. Rolige løpeturer, langturer, tempoøkter, konkurranser, anaerobe økter, blandede økter og ukjente økttyper inngår ikke som kvalitetsøkter.

Klassifiseringen er den eksisterende historiske klassifiseringen. Når `use_manual_session_reviews=true`, brukes bekreftet eller korrigert manuell økttype etter de samme reglene som øvrige analyser. `use_fit_interval_fallback` kan slås på på samme måte. Ingen ny klassifiseringsalgoritme er lagt til.

## Øktpar og tidsintervall

Løpeaktivitetene sorteres kronologisk. Hver kvalitetsøkt i analyseperioden kobles til den umiddelbart foregående kvalitetsøkten. En rolig løpetur mellom to kvalitetsøkter hopper ikke over den første kvalitetsøkten. Den forrige kvalitetsøkten trenger ikke gyldig fart ved 150 bpm. Bare den påfølgende økten må ha prestasjonsmåling.

Tidsintervallet er `next_activity.start_time - previous_activity.end_time`, målt i timer med UTC. Hvis sluttid mangler, kan starttid pluss dokumentert `elapsed_duration` brukes. Kilden merkes `END_TIME` eller `START_PLUS_ELAPSED_DURATION`. `moving_duration` brukes ikke.

Primæranalysen bruker intervaller fra og med 12 til og med 168 timer. Manglende tidsstempel, overlapp, negativt intervall og intervall utenfor grensene rapporteres som eksklusjon. Grensene er operative analysegrenser.

Historikken leses fra minst 7 dager før periodestart, og lenger tilbake når det trengs for å finne forrige kvalitetsøkt. Bare den påfølgende økten må ligge i analyseperioden. Standardperiode er 36 måneder.

## Mellomliggende trening

Fra allerede lastede aktiviteter registreres antall mellomliggende løpeturer, løpsminutter, ukjente økter og andre belastende økter.

- `recovery_run` og `easy_aerobic` regnes som mellomliggende rolige løpeturer.
- `tempo`, `long_aerobic`, `steady`, `anaerobic`, `race` og `mixed` regnes som annen belastende løping. Paret holdes da utenfor primæranalysen.
- Ukjent mellomliggende økttype regnes som uavklart belastning og holdes utenfor primæranalysen.
- Mellomliggende minutter summeres fra `duration`, eller fra `elapsed_duration` når `duration` mangler. Mangler begge, er minuttene ukjente. Ukjent varighet erstattes ikke med null, heller ikke når andre mellomliggende løpeturer i samme øktpar har kjent varighet.
- Gruppemedian for mellomliggende minutter beregnes bare når alle øktpar i gruppen har kjent varighet. Sammenligning av mellomliggende belastning hopper over grupper med ukjent varighet. Manglende varighet merkes `MISSING_INTERVENING_DURATION`.

Ingen registrert mellomliggende løpetur er ikke dokumentert fullstendig hvile. Annen fysisk aktivitet kan ha forekommet. Det beregnes ingen ny belastningsmodell.

## Prestasjon

Farten kommer fra `load_speed_observations()`. Én påfølgende kvalitetsøkt bidrar med høyst én observasjon. Gjennomsnittsfart for hele økten brukes ikke, og hastigheter interpoleres ikke. Fart ved 150 bpm under en intervalløkt kan være målt under oppvarming eller rolige deler. Resultatet er ikke en direkte måling av arbeidsdrag eller maksimal kapasitet.

## Grupper

- `SHORT`: 12 til under 36 timer
- `AROUND_48H`: 36 til under 60 timer
- `AROUND_72H`: 60 til under 84 timer
- `AROUND_96H`: 84 til under 108 timer
- `LONG`: 108 til og med 168 timer

Medianer vises fra 5 gyldige øktpar, kvartiler fra 8. Antall øktpar vises også når grunnlaget er tynt. Gruppene rangeres ikke.

Spearman-korrelasjon mellom intervalltimer og observert fart beregnes bare ved minst 30 gyldige øktpar, minst 90 kalenderdagers spenn, interkvartilbredde i intervallene på minst 24 timer og variasjon i løpsfart. Statistisk signifikans beregnes ikke. Påfølgende øktpar kan dele en aktivitet og er derfor ikke uavhengige. Spearman kan overse sammenhenger som ikke er monotone.

## Dekning og begrensninger

`pair_coverage_pct` er gyldige øktpar delt på kvalitetsøkter i analyseperioden. Eksklusjoner skilles mellom manglende tidligere kvalitetsøkt, manglende tidsstempel, ugyldig eller overlappende intervall, intervall utenfor grensene, usikker klassifisering, annen mellomliggende hard belastning og manglende segmentobservasjon.

Gruppene sammenlignes for faktisk puls, temperatur, fordeling av terskel- og VO2-økter, mellomliggende løpsmengde og tidsmessig fordeling. Vesentlig ulik sammensetning av økttyper merkes. Visningen viser de kvalitetsårsakene som gjelder resultatet, sammen med gruppenes medianpuls, temperatur, mellomliggende minutter og økttyper. Sykdom, formutvikling, søvn, annen trening og selvvalgte hviledager kan påvirke resultatene. Det gjøres ingen matematisk korreksjon.
