# Søvnvarighet og løpsfart ved samme puls

`GET /api/analysis/personal/sleep-speed-response` er en individuell, historisk og eksplorativ analyse. Den undersøker om lengre søvn foregående natt historisk har falt sammen med høyere observert løpsfart ved standardisert puls. Analysen gir ingen søvn- eller treningsanbefaling og søker ikke optimal søvnvarighet.

## Datakilder

- `Sleep.total_sleep_time` er lagret i sekunder og regnes om til timer i analysetjenesten. Manglende varighet erstattes ikke med tiden mellom `bedtime` og `wake_time`. Originale søvnrader skrives ikke om.
- `Sleep.wake_time` og `Sleep.bedtime` lagres som tidspunkt. Naive verdier tolkes som UTC, på samme måte som `sleep_data_mapping.py`.
- `Sleep.sleep_date` er den kalenderdatoen synken ba Garmin om. `sleep_sync_service.py` lagrer den forespurte datoen. Koden dokumenterer ikke om Garmin-datoen er kvelden for leggetid eller morgenen for oppvåkning. Datoen forskyves derfor ikke automatisk med én dag.
- Garmin-klienten foretrekker GMT-tidsstempler for søvnstart og søvnslutt, og faller tilbake til lokale tidsstempler. Lokale tidsstempler uten sone blir også lagret som UTC. Oppvåkningstid er derfor det eneste feltet som kan bekrefte at søvnen var avsluttet før løpeturen.
- `Activity.start_time` lagres som UTC. SQLite leverer naive tidspunkt, som tolkes som UTC. `Activity.local_start_date` er den lokale kalenderdagen og brukes til analysevinduet, ikke til å velge søvn.
- Løpsfarten kommer fra `load_speed_observations()`: lagrede stabile løpssegmenter, puls innenfor ±2 slag rundt målpulsen, eksisterende kvalitetsfiltre og én observasjon per aktivitet. Farten interpoleres ikke. Gjennomsnittspuls for hele aktiviteten brukes ikke.

## Tidskobling

Hver kvalifisert løpetur kobles til siste avsluttede hovedsøvn med dokumentert oppvåkning før aktivitetsstart. Oppvåkningen må ligge høyst 24 timer før start. Sammenligningen skjer på UTC-tidspunkt, slik at sommer- og vintertid ikke endrer rekkefølgen.

Søvn uten `wake_time` kan ikke bekrefte tidsrekkefølgen. En slik rad registreres som `DATE_ONLY_SLEEP_MATCH` og `UNCERTAIN_TIME_MATCH`, og holdes utenfor primæranalysen.

Når flere kvalifiserte løpeturer følger samme søvnperiode, brukes den første. Senere løpeturer registreres som `MULTIPLE_ACTIVITIES_AFTER_SAME_SLEEP`.

Søvndata leses samlet for analyseperioden, med historikk tilbake for trenetersvinduet og referanseperioden. Enkeltnattskoblingen bruker fortsatt bare søvnrader fra to døgn før periodestart til ett døgn etter periodeslutt. Aktivitetsstart leses i ett oppslag. Det gjøres ingen databaseoppslag per aktivitet, ingen FIT-innlasting og ingen Garmin-kall.

## Analyseperiode og kvalitetsregler

Standardperioden er siste 12 måneder. Vinduet bruker samme mekanisme som øvrige personlige historikker: siste komplette dag er dagen før referansedagen. Aktiviteter på eller etter referansedagen inngår ikke. Aktiviteter uten positiv varighet regnes som ufullførte og holdes utenfor.

Primæranalysen bruker søvnvarighet fra og med 2 timer til og med 14 timer. Verdier utenfor intervallet, null, negative verdier, NaN og uendelige verdier ekskluderes med årsak.

Spearman-korrelasjon mellom søvnvarighet i timer og observert fart ved målpulsen beregnes bare når alle disse holder:

- minst 30 gyldige observasjoner
- minst 60 kalenderdager mellom første og siste observasjon
- interkvartilbredde i søvnvarighet på minst 30 minutter
- variasjon i løpsfart

Ellers er korrelasjonen `null`, og kvalitetsårsakene returneres sammen med dekningen. Statistisk signifikans beregnes ikke.

## Deskriptive grupper

Observasjonene deles i faste intervaller:

- `SHORT`: under 6,5 timer
- `INTERMEDIATE`: fra og med 6,5 til under 7,5 timer
- `LONG`: fra og med 7,5 timer

Dette er analyseintervaller, ikke medisinske anbefalinger. Medianer vises fra 5 observasjoner i gruppen. Kvartiler vises fra 8. Gruppene rangeres ikke.

Analysen beskriver faktisk puls, temperatur og om gruppene ligger i ulike deler av perioden. Vesentlig pulsforskjell følger den eksisterende grensen på 1,5 slag. Temperatur sammenlignes med eksisterende temperaturregler. Median dato mer enn 90 dager fra hverandre flagges. Manglende temperatur rapporteres. Det gjøres ingen matematisk korreksjon. Endringer i fysisk form over tid kan påvirke sammenhengen.

## Dekning

`sleep_coverage_pct` er `valid_observation_count / eligible_activity_count`. Nevneren er kvalifiserte, fullførte løpeturer i perioden med observert fart ved målpulsen. `matched_sleep_count` er løpeturer med verifisert oppvåkningstid før varighetsfilter og før regelen om flere løpeturer etter samme søvn.

Eksklusjonsårsaker skiller blant annet manglende søvn, ugyldig søvnvarighet, usikker tidskobling og flere aktiviteter etter samme søvn.

## Visning

Fanen Personlig viser seksjonen «Søvn og løpsprestasjon» under treningsresponsen. Beregningen starter først når brukeren ber om den. Visningen har ingen nye grafer. Når svaret inneholder `cumulative_sleep_response`, vises en sammenleggbar seksjon «Søvn de siste tre nettene». Eldre svar uten dette objektet viser fortsatt bare enkeltnattsanalysen, og det gjøres ingen ekstra kall.

## Søvn de siste tre nettene

`cumulative_sleep_response` er en individuell og eksplorativ tilleggsanalyse i samme svar. Eksponeringen er samlet søvnavvik de siste tre nettene, og utfallet er observert løpsfart ved 150 bpm.

Siste dokumenterte oppvåkning før løpeturen gir lokal oppvåkningsdato D med `local_date_from_utc()`. `Sleep.sleep_date` brukes ikke som oppvåkningsdato. Koblingen gjenbruker `match_sleep_for_activity()`. Trenettersvinduet er D, D-1 og D-2. Hver natt må ha én entydig hovedsøvn med dokumentert oppvåkning og gyldig varighet fra 2 til 14 timer. Like rader med samme oppvåkning, leggetid og varighet telles som én natt. Ulike søvnperioder på samme lokale oppvåkningsdato regnes som motstridende. Manglende natt erstattes ikke, interpoleres ikke og fylles ikke med median. Søvn uten oppvåkningstid etablerer ikke oppvåkningsdato.

Personlig referanse er median søvn fra D-30 til og med D-3. Minst 21 gyldige unike netter kreves. Treningsfrie dager inngår når søvn er registrert. De tre aktuelle nettene og senere netter inngår ikke. Avviket er summen av de tre nettene minus tre ganger referansemedianen. Både positive og negative verdier beholdes. Personlig normalnivå er historisk søvnmengde, ikke dokumentert fysiologisk søvnbehov.

Én kvalifisert løpetur brukes per oppvåkningsdato. Hvis flere løpeturer har samme oppvåkningsdato, brukes den første. Farten interpoleres ikke.

Spearman krever minst 30 observasjoner, minst 60 kalenderdager, interkvartilbredde i avviket på minst 1 time og variasjon i løpsfart. Ellers er korrelasjonen `null`, kvalitetsårsakene returneres og dekningen beholdes. Statistisk signifikans beregnes ikke. Antall netter og lengden på referansen optimaliseres ikke. Overlappende trenettersvinduer kan gjøre observasjonene statistisk avhengige.

Deskriptive grupper:

- `BELOW_USUAL`: under −1,5 timer
- `NEAR_USUAL`: fra og med −1,5 til og med +1,5 timer
- `ABOVE_USUAL`: over +1,5 timer

Medianer vises fra 5 observasjoner, kvartiler fra 8. Gruppene rangeres ikke. Hver gruppe viser også median søvn siste natt. Trenetersmålet inkluderer siste natt og kan derfor ikke isolere de to tidligere nettene. Det gjøres ingen matematisk korreksjon og ingen multivariat analyse.

`three_night_coverage_pct` er komplette trenettersvinduer delt på kvalifiserte løpeturer. `analysis_coverage_pct` er gyldige observasjoner med tilstrekkelig referanse delt på samme nevner. Eksklusjoner skiller manglende søvn siste natt, usikker datokobling, motstridende søvnrader, manglende tidligere netter, utilstrekkelig referansehistorikk og flere løpeturer på samme oppvåkningsdato. Manglende trenetershistorikk reduserer ikke enkeltnattsanalysen.

## Begrensninger

Korrelasjon er ikke årsakseffekt. Søvnscore, søvnfaser, HRV og Body Battery inngår ikke. Analysen endrer ikke readiness, coaching, Garmin-synkronisering eller segmentering.
