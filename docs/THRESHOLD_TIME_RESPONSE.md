# Tid nær terskelpuls og senere løpsfart

`GET /api/analysis/personal/threshold-time-response` er skrivebeskyttet. Endepunktet undersøker historisk samvariasjon mellom registrerte minutter nær terskelpuls per uke og etterfølgende endring i observert løpsfart ved konstant puls.

Standard er 150 slag og 36 måneder. `target_hr_bpm`, `months` og `as_of_date` støttes. Analysen tar ikke parametere for manuell øktklassifisering eller FIT-reserveklassifisering. Den bruker registrerte pulsmålinger direkte.

Analysen beregner ikke optimal terskeldose og gir ingen treningsanbefaling.

## Analyseblokker

Blokkene er de samme 70-dagersblokkene som `load-speed-response`: 21 dager referanse, 28 dager belastning og 21 dager oppfølging. Målpuls, analysevinduer, hastighetsobservasjoner, pulsobservasjoner, prestasjonsendring, kvalitetskrav og TSS er uendret.

En blokk må allerede være gyldig i belastningsanalysen før den kan inngå her. `speed_change_pct` er den samme verdien som i belastningsanalysen.

## Registrert tid nær LT2

For hver relevant løpeaktivitet i belastningsperioden brukes `calculate_threshold_time()`. Økttypen påvirker ikke målingen. Rolige turer, langturer, tempoøkter, terskeløkter, VO2-intervaller, konkurranser og blandede løpeturer inngår når de passerer det samme løpsfilteret som enkeltaktivitetsanalysen, uten tredemølle.

Historisk LT2 hentes én gang med `threshold_history_rows()` og slås opp med `thresholds_on_local_day()` på lokal aktivitetsdato. Samme avrunding som enkeltaktivitetsanalysen brukes. Fremtidig LT2, dagens LT2 og gjennomsnittspuls brukes ikke som reserve.

Tidsseriene leses med `DataStorage.get_activity_details_map()` i avgrensede batcher. Bare aktiviteter i belastningsperiodene behandles, og hver unik aktivitet beregnes én gang per forespørsel. Analysen kaller ikke Garmin og skriver ikke til databasen.

`near_lt2_minutes_total` er summen av `near_lt2_time_seconds` delt på 60. `near_lt2_minutes_per_week` er den summen delt på 4.

Bare aktiviteter med kvalitet `GOOD` eller `MODERATE` er brukbare målinger. En slik aktivitet med null sekunder nær LT2 er en gyldig nullobservasjon. Manglende FIT, manglende LT2 eller ukjent målegrunnlag telles ikke som null minutter. Observerte minutter skaleres ikke opp ved manglende dekning.

## Dekning og kvalitet

Aktivitetsdekning er andelen unike løpeaktiviteter med brukbar måling. Varighetsdekning er andelen av samlet registrert løpetid som tilhører disse aktivitetene. Samlet pulsdekning er tidsvektet: summen av gyldige pulssekunder delt på total registrert løpetid. Manglende aktivitetsvarighet gjør dekningen udefinert og ekskluderer blokken.

En analyseblokk er gyldig når:

- belastningsblokken er gyldig
- det finnes minst én relevant løpeaktivitet
- alle relevante løpeaktiviteter har dokumentert varighet
- aktivitetsdekningen er minst 90 prosent
- varighetsdekningen er minst 95 prosent
- samlet pulsdekning er minst 90 prosent av total registrert løpetid

Grensene er navngitte konstanter og operative kvalitetsheuristikker. Delvis observerte verdier returneres diagnostisk. Utilstrekkelige blokker inngår ikke i korrelasjon eller dose-respons.

Når observerte minutter er null og dekningen er ufullstendig, merkes blokken `ZERO_OBSERVED_WITH_INCOMPLETE_COVERAGE`. Det er ikke dokumentert fravær av trening nær terskelpuls.

## Korrelasjon og samvariasjon

Korrelasjonen gjenbruker Spearman-beregningen fra belastningsanalysen, med `near_lt2_minutes_per_week` mot `speed_change_pct`. Den krever minst 8 gyldige blokker, minst 3 ulike eksponeringsnivåer og variasjon i fartsendringen. Like rangverdier, leave-one-out og retningsstabilitet følger den eksisterende beregningen.

Samme gyldige blokker brukes til Spearman-korrelasjon mellom minutter per uke og gjennomsnittlig ukentlig TSS. Absolutt korrelasjon på minst 0,7 gir `HIGH_LOAD_CONFOUNDING_RISK`. Fortegnet beholdes. Det gjøres ingen statistisk korreksjon for TSS.

## Dose-respons

Gyldige blokker grupperes etter uavrundede minutter per uke:

- 0 til under 15
- 15 til under 30
- 30 til under 45
- 45 til under 60
- 60 eller mer

Gruppene er beskrivende kategorier. De optimaliseres ikke etter observert fremgang. Små grupper vises med samme usikkerhetsmerking som øvrige frekvensanalyser.

## Visning

Oversikten «Hva henger sammen med din løpsfremgang?» viser variabelen «Tid nær terskelpuls» ved siden av terskelfrekvens. Den historiske FIT-gjennomgangen starter først når brukeren velger «Beregn historisk tid nær terskelpuls». Cache-nøkkelen inneholder målpuls, historikk og referansedato, og endres ikke av manuell klassifisering eller FIT-reservekilde.
