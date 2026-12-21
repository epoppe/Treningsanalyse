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

Status fra FIT-innlesingen bevares. `get_activity_details_map()` returnerer fortsatt `(found, status)`. En ugyldig aktivitets-ID feiler ikke lenger hele batchen. Status skilles i `available`, `file_missing`, `activity_not_found`, `invalid_activity_id`, `empty_timeseries`, `missing_columns` og `processing_error`. Eksisterende forbrukere som bare behandler `processing_error` som teknisk feil, får fortsatt manglende serie når status ikke er en vellykket lesing. Rå treningsdata logges ikke.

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

## Datadekning

Svaret inneholder `coverage_diagnostics`. Diagnostikken bygges av de samme løpeaktivitetene, den samme historikklisten og de samme FIT-batchene som analysen allerede har hentet. Den gjør ingen ekstra FIT-innlesing, ingen databaseoppslag per aktivitet og ingen full gjennomgang av Parquet-filen.

Hver aktivitet telles én gang. En aktivitet kan ha flere årsakskoder samtidig. `exclusion_reason_counts` summerer derfor ikke til antall aktiviteter.

Prosentverdiene bruker disse nevnerne:

- `fit_coverage_pct`, `historical_lt2_coverage_pct` og `usable_measurement_coverage_pct` deles på `total_running_activity_count`
- månedlige prosentverdier deles på `running_activity_count` i samme måned
- når nevneren er 0, er prosentverdien `null`, ikke 0

`historical_lt2_coverage_pct` i diagnostikken bruker gyldig historisk LT2. Det skilles fra om en observasjon finnes. Datoene `first_historical_lt2_date` og `last_historical_lt2_date` tar bare med observasjoner på eller før analysens referansedato.

Dekningsmatrisen er gjensidig utelukkende:

- `fit_and_valid_lt2`
- `fit_without_valid_lt2`
- `no_fit_with_valid_lt2`
- `no_fit_without_valid_lt2`
- `unresolved_fit_status` ved teknisk FIT-feil

Summen er lik antall relevante løpeaktiviteter. Tilgjengelig kildedata er ikke det samme som en brukbar måling etter kvalitetskontroll.

`monthly_coverage` inneholder bare kalendermåneder som har analyserte løpeturer i belastningsperiodene. Måneder uten slike aktiviteter utelates. `partial_month` markerer måneder som belastningsperiodene ikke dekker fullt ut. Oversikten er ikke en fullstendig kalendermåned når dette flagget er satt.

Blokkdiagnostikken skiller perioder som allerede var ekskludert i belastningsanalysen, fra perioder som senere faller bort på terskeltidskravene:

- `possible_block_count = excluded_by_base_quality_count + base_valid_block_count`
- `base_valid_block_count = excluded_by_threshold_time_quality_count + threshold_time_valid_block_count`

`block_exclusion_reason_counts` beholder alle årsaker, også når flere gjelder samme blokk. Ekskluderingsreglene er uendret.

Begrensningstekstene er deterministiske opptellinger. Teknisk lesefeil beskrives som lokal datalagringsfeil. Manglende lokal FIT-tidsserie beskrives ikke som dokumentert manglende Garmin-data, og teksten anbefaler ikke ny synkronisering.

Diagnostikken returneres også når ingen blokker er gyldige, når FIT eller historisk LT2 mangler, og når korrelasjon eller dose-respons ikke kan beregnes.

## Historisk intensitetsfordeling

Hver analyseblokk kan også ha `intensity_distribution` for den samme 28-dagers belastningsperioden. Fordelingen gjenbruker de allerede innleste tidsseriene, den samme historikklisten og `calculate_three_zone_distribution()`. Pulstidsserien forbehandles én gang per aktivitet og brukes både til terskeltid og intensitetsfordeling.

Historisk LT1 og LT2 bestemmes på aktivitetens lokale dato. Lav intensitet er puls til og med LT1. Moderat intensitet er puls over LT1 og til og med LT2. Høy intensitet er puls over LT2. Tid nær LT2 telles ikke på nytt.

Sekundene i hver sone summeres over de brukbare aktivitetene. Prosentene beregnes deretter fra samlet gyldig pulstid. Gjennomsnitt av aktivitetsprosenter brukes ikke. Ukjent pulstid inngår ikke i nevneren. Manglende måling returneres som tom verdi, ikke som null sekunder.

Bare aktiviteter med intensitetskvalitet `GOOD` eller `MODERATE` inngår. Blokken krever minst 90 prosent aktivitetsdekning, minst 95 prosent varighetsdekning og minst 90 prosent pulsdekning for aktivitetene som inngår i fordelingen, og belastningsblokken må allerede ha gyldig måling av løpsfremgang. `ESTIMATED_LT1` er et informasjonsflagg og ekskluderer ikke blokken alene.

Intensitetsanalysen har egen gyldighetsstatus. Manglende intensitetsdata endrer ikke `threshold_time_valid`, `near_lt2_time_seconds` eller `speed_change_pct`.

`intensity_distribution_response` undersøker bare andelen lav intensitet mot `speed_change_pct` ved den valgte standardiserte pulsen, med 150 slag som standard. Spearman-beregningen krever minst 8 gyldige blokker, minst 3 ulike andeler lav intensitet og variasjon i fartsendringen. Leave-one-out følger den eksisterende beregningen. Det beregnes ikke egne korrelasjoner for moderat og høy intensitet, fordi andelene summerer til 100 prosent og er innbyrdes avhengige.

Medianene for lav, moderat og høy intensitet beregnes hver for seg over gyldige blokker og summerer ikke nødvendigvis til 100 prosent. Treningsmengde og andre treningsforhold kan påvirke sammenhengen. Analysen er deskriptiv og gir ingen treningsanbefaling.

## Historisk sammenligning av intensitetsmønstre

`intensity_pattern_response` klassifiserer de allerede beregnede andelene i hver intensitetsblokk. Sonene beregnes ikke på nytt. Klassifiseringen bruker uavrundede verdier og krever at andelene ligger mellom 0 og 100 og summerer til 100 innenfor toleransen `1e-6`.

Kategoriene er operative heuristikker, ikke vitenskapelig validerte treningsmodeller:

- `LOW_INTENSITY_DOMINANT`: lav intensitet minst 90 prosent og høy intensitet under 5 prosent
- `POLARIZED_LIKE`: lav intensitet minst 70 prosent, høy intensitet minst 10 prosent, og høy intensitet minst 5 prosentpoeng større enn moderat intensitet
- `PYRAMIDAL_LIKE`: lav intensitet minst 70 prosent, moderat intensitet minst 5 prosentpoeng større enn høy intensitet, og høy intensitet over 0 prosent
- `MIXED`: gyldig fordeling som ikke oppfyller kravene over
- `INSUFFICIENT_DATA`: ugyldig blokk eller ugyldige prosentverdier

`LOW_INTENSITY_DOMINANT` vurderes før de andre kategoriene. Grensene optimaliseres ikke ut fra historiske resultater. Hver gyldig blokk får nøyaktig én kategori.

Den primære sammenligningen er mellom polarisert og pyramidalt mønster. Den krever minst 8 gyldige intensitetsblokker og minst 4 blokker i hver av de to kategoriene. Differansen er median fartsendring for polarisert mønster minus median fartsendring for pyramidalt mønster, i prosentpoeng. Resultatmedianer vises først ved minst 3 blokker. Kvartiler vises først ved minst 5 blokker. Kravene er operative og er ikke statistisk signifikans.

Ukentlig løpstid hentes fra `total_running_duration_seconds`, som allerede er beregnet for belastningsperioden. Det gjøres ingen nye databaseoppslag. Hvis høyeste median er mer enn 25 prosent større enn laveste positive median, merkes sammenligningen `TRAINING_VOLUME_MISMATCH`. Manglende volum gir `TRAINING_VOLUME_UNKNOWN`.

LT1 er estimert. Puls reagerer forsinket ved korte drag. Pulsbasert tid kan avvike fra planlagt intensitet. Treningsmengde og utgangsform kan variere. Historisk samvariasjon dokumenterer ikke årsak. Det gjøres ingen matematisk justering.

## Visning

Oversikten «Hva henger sammen med din løpsfremgang?» viser variabelen «Tid nær terskelpuls» ved siden av terskelfrekvens. Den historiske FIT-gjennomgangen starter først når brukeren velger «Beregn historisk tid nær terskelpuls». Cache-nøkkelen inneholder målpuls, historikk og referansedato, og endres ikke av manuell klassifisering eller FIT-reservekilde.

Detaljvisningen har en sammenleggbar seksjon «Datadekning og manglende målinger» med FIT-dekning, historisk terskelpuls, brukbare målinger og gyldige analyseperioder. En egen sammenleggbar tabell viser månedlig dekning. Visningen bruker samme analysesvar og gjør ingen ekstra API-kall. Eldre svar uten `coverage_diagnostics` vises fortsatt.

Samme detaljvisning viser «Intensitetsfordeling og løpsfremgang» med median andel lav, moderat og høy intensitet, antall gyldige analyseperioder, sammenhengen mellom lav intensitet og senere løpsfremgang og stabiliteten i sammenhengen. Ved utilstrekkelig grunnlag står det at det er for få perioder med tilstrekkelige pulsmålinger. Metodebegrensningen om estimert grense mellom lav og moderat intensitet vises alltid. Eldre svar uten `intensity_distribution_response` vises fortsatt. Analysen starter fortsatt bare når brukeren velger å beregne historisk tid nær terskelpuls.

Under intensitetsfordelingen vises «Hvordan har ulike treningsfordelinger sammenfalt med løpsfremgang?» med en tabell over kategori, antall perioder, median fartsendring og ukentlig løpstid. Ved utilstrekkelig grunnlag vises antall perioder og minimumskravene, uten rangering. Eldre svar uten `intensity_pattern_response` vises fortsatt.

## Sensitivitet for estimert LT1

Samme svar kan inneholde det valgfrie objektet `lt1_sensitivity`. Hovedberegningen bruker fortsatt `thresholds_on_local_day()`, der LT1 er `round(LT2 * 0.85, 0)`. Analysen finner ikke brukerens fysiologiske LT1 og endrer ikke LT2.

For hver aktivitet beregnes tre scenarioer fra den allerede avrundede LT1-verdien på aktivitetens lokale dato:

- `LOWER_LT1`: eksisterende LT1 minus 3 slag
- `BASELINE`: eksisterende LT1
- `HIGHER_LT1`: eksisterende LT1 pluss 3 slag

Forskyvningen er en diagnostisk heuristikk, ikke et statistisk konfidensintervall. Manglende terskel, ikke-endelige verdier, LT1 som ikke er positiv og LT1 som er større enn eller lik LT2 avvises. Et forskjøvet LT1 som bryter de samme kravene avvises også. Ugyldige terskler korrigeres ikke.

Scenarioene gjenbruker den preparerte pulstidsserien fra `measure_activity()`. FIT-data leses ikke på nytt, og tidsserien sorteres ikke per scenario. `BASELINE` gjenbruker den eksisterende intensitetsfordelingen. Lav intensitet er puls til og med LT1, moderat intensitet er puls over LT1 og til og med LT2, og høy intensitet er puls over LT2.

Bare analyseblokker med samme brukbare aktivitetsgrunnlag og gyldig intensitetsresultat i alle tre scenarioer sammenlignes. Blokker som ikke kan sammenlignes, telles i `excluded_block_count` og `exclusion_counts`. Innenfor numerisk toleranse skal lav intensitet ikke synke når LT1 øker, moderat intensitet skal ikke øke, høy intensitet og samlet gyldig pulstid skal være uendret, og intensitetsandelene skal summere til 100 prosent.

Over sammenlignbare blokker rapporteres median andel lav intensitet for hvert scenario, medianen av blokkenes spennvidde i prosentpoeng og største spennvidde. En blokk er stabil når alle tre scenarioer gir samme operative klassifisering. Stabilitet på minst 80 prosent er `STABLE`, minst 60 og under 80 prosent er `MODERATELY_SENSITIVE`, og under 60 prosent er `SENSITIVE`. Færre enn 8 sammenlignbare blokker gir `INSUFFICIENT_DATA`. Grensene er diagnostiske heuristikker.

Den eksisterende sammenligningen av polarisert og pyramidalt mønster gjentas for hvert scenario på det samme sammenlignbare grunnlaget, med de samme minimumskravene. Retningsendring krever at minst ett gyldig resultat er positivt og minst ett er negativt. Null er en nøytral verdi. Hvis ett scenario mangler sammenligningsgrunnlag, er retningsrobustheten ukjent. Manglende resultat presenteres ikke som støtte for hovedberegningen. Det beregnes ingen nye korrelasjoner.

Detaljvisningen har den sammenleggbare seksjonen «Hvor følsom er analysen for estimert LT1?» med median andel lav intensitet og antall polariserte og pyramidale perioder. Scenarioene fastslår ikke brukerens faktiske LT1. Eldre svar uten `lt1_sensitivity` vises fortsatt.
