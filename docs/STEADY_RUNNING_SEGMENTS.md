# Stabile løpssegmenter

`identify_steady_running_segments` finner stabile løpssegmenter i én normalisert FIT-tidsserie. Funksjonen sammenligner ikke historikk og lagrer ingenting. Lagring skjer bare når kalleren eksplisitt bruker `steady_running_segment_store`.

## Bruk

```python
from app.services.steady_running_segment_service import identify_steady_running_segments

result = identify_steady_running_segments(
    activity_id,
    fit_series,  # lag 2: timestamp, speed, heart_rate, distance, altitude, cadence, temperature
    activity_type_key="running",
)
```

`fit_series` skal komme fra lag 2, for eksempel `load_fit_series`. Funksjonen leser ikke Garmin JSON.

Bare utendørs løp i `RUNNING_TYPE_KEYS` vurderes. Mølle og andre aktiviteter gir tomt resultat.

Skrivebeskyttet kontroll mot lokal lagring:

```bash
python scripts/validate_steady_running_segments.py --days 180
```

Scriptet bruker `load_fit_series(..., allow_raw_materialize=False)`. Det gjør ingen Garmin-kall, ingen materialisering, ingen databaseoppdatering og ingen endring av Parquet. Bare `--output-json` og `--output-csv` skriver filer. Rapportene skal ikke committes.

Hver aktivitet leses én gang fra Parquet. Den innleste serien sendes videre til `load_fit_series` og segmentanalysen. Databasespørringen henter bare aktivitets-id, starttid og aktivitetstype, uten `detailed_metrics`. Parquet-lesingen tar med `timestamp`, `speed`, `heart_rate`, `distance`, `altitude` og, når de finnes, `cadence` og `temperature`. GPS-kolonner lastes ikke. Manglende valgfrie kolonner gir ikke `INVALID_SCHEMA`. Skjemaet åpnes én gang per valideringskjøring.

Rapporten har en `performance`-seksjon med `database_query_seconds`, `parquet_read_seconds`, `segment_analysis_seconds`, `report_aggregation_seconds`, `total_elapsed_seconds`, `parquet_read_count`, `database_query_count`, `activities_per_second`, `median_activity_seconds` og `p95_activity_seconds`. Tidene måles med `time.perf_counter()`.

`--reference-time` setter både nedre og øvre grense for `--days`, slik at senere aktiviteter ikke fortrenger utvalget når kontrollen gjentas.

Rapporten skiller legitimt manglende FIT-data fra tekniske feil. Aktivitetsstatus er `SUCCESS`, `NO_FIT_DATA`, `PARQUET_NOT_FOUND`, `PARQUET_READ_ERROR`, `INVALID_SCHEMA`, `INVALID_ACTIVITY_ID`, `INVALID_TIMESERIES` eller `ANALYSIS_ERROR`. `validation_status` er `SUCCESS`, `PARTIAL_SUCCESS`, `FAILED` eller `NO_DATA`. Manglende eller uleselig Parquet er en feil i datakilden, ikke en aktivitet uten FIT-data.

`examined_activities` skal være summen av `successfully_analyzed_activities`, `missing_fit_activities` og `failed_activities`. Vellykket analyserte aktiviteter skal være summen av aktiviteter med og uten godkjente segmenter. Godkjent segmenttid kan høyst overstige analyserbar tid med 0,01 sekund avrunding. Dekningsgrader klippes ikke til 0 eller 1. Avvik står i `consistency_errors`.

Rapportstier avvises før skriving dersom de peker på databasen, SQLite WAL/SHM, `activity_details.parquet` eller samme fil som den andre rapporten. Sammenligningen bruker absolutte stier, symbolske lenker, hardlenker og plattformens regler for store og små bokstaver. Rapportfiler skrives atomisk.

## Enheter

- Hastighet: m/s. `mean_speed_kmh` og `pace_seconds_per_km` bruker eksisterende konvertering.
- Distanse: meter.
- Høyde: meter.
- Puls: slag per minutt.
- Stigning: prosent, høydeendring delt på horisontal distanse.
- Tid: faktisk medgått tid mellom tidsstempler. Én record er ikke ett sekund.

Manglende grunnlag gir `None`, ikke kunstig null.

## Forbehandling

Tidsserien sorteres, ugyldige tidsstempler fjernes, og duplikater beholder siste record. NaN og infinity blir manglende verdier. Puls utenfor 40–230 bpm regnes som ugyldig.

Korte signalutfall på høyst 5 sekunder interpoleres lineært. Lengre gap og pauser interpoleres ikke.

GPS-spikes dempes når en måling både er minst 6,5 m/s og minst 2,0 m/s over lokal median. Hastighet glattes med rullerende median over omtrent 7 sekunder. Høyde glattes over omtrent 11 sekunder. Glattingen fyller ikke hull som står igjen etter interpolasjonen. Stopp er glattet hastighet under 1,0 m/s. Manglende hastighet regnes ikke som stopp, og avvises som `MISSING_SPEED` når dekningen er under 95 %. Etter stopp kreves 20 sekunders stabilisering før et nytt segment kan starte.

Distanse og tidsstempler beregnes på segmentets start- og sluttid. Når grensen ligger mellom to målinger med høyst 5 sekunders avstand, interpoleres kumulativ distanse.

## Segmentvalg

Alle terskler er foreløpige heuristikker som senere kan kalibreres mot reelle data.

- Oppvarming: første 600 sekunder utelates.
- Minste varighet: 180 sekunder.
- Største varighet: 600 sekunder.
- Kandidater ligger på 30-sekundersgitteret etter oppvarming.
- Gjennomsnittshastighet: 2,2–6,0 m/s.
- Variasjonskoeffisient for glattet hastighet: høyst 5 %.
- Absolutt gjennomsnittsstigning: høyst 1,5 %.
- Hastighetsdekning: minst 95 %.
- Pulsdekning: minst 90 %.
- Største sammenhengende datagap: 5 sekunder.
- Lokal stigning beregnes først når horisontal distanse er minst 20 meter.
- Absolutt lokal stigning over 3,5 % avviser segmentet som variabelt terreng.
- Høydedekning under 90 % gir ikke flat klassifisering.

Hvert kandidatvindu valideres med samme vurderingsfunksjon. Et godkjent langt vindu gjør ikke automatisk alle delvinduer gyldige.

Valget er dynamisk programmering over ikke-overlappende vinduer, med denne prioriteringen:

1. Mest godkjent tid med kjent høyde.
2. Mest egnet tid, inkludert segmenter med ukjent høyde.
3. Færrest segmenter når tidene er like.
4. Jevnest segmentlengder, målt som lavest sum av kvadrerte varigheter.

Ved fortsatt likhet velges den leksikografisk tidligste inndelingen. En stabil periode på 1320 sekunder etter oppvarming blir derfor 420 + 450 + 450 sekunder, ikke 600 + 600 og 120 forkastede sekunder.

Ferdige segmenter overlapper ikke og krysser ikke stopp eller datagap over 5 sekunder.

Puls brukes bare til dekning, ugyldige målinger og beskrivende statistikk. Pulsdrift og pulsvariasjon påvirker ikke hvilke segmenter som velges.

## Stigning

Gjennomsnittlig netto høydeforskjell er ikke nok. Algoritmen registrerer også median lokal stigning, variasjon i lokal stigning og samlet stigning og fall. Motbakke etterfulgt av tilsvarende nedoverbakke avvises som `VARIABLE_TERRAIN` eller `EXCESSIVE_GRADE`.

Mangler høyde, returneres ellers gyldige segmenter separat i `grade_unknown_segments` med flaggene `grade_unknown` og `reduced_comparison_suitability`.

## Resultat og diagnostikk

Hvert segment har blant annet varighet, distanse, hastighet, tempo, pulsstatistikk, stigning, dekning, kvalitetsflagg og `algorithm_version` `steady-run-v3`.

Diagnostikken skiller vurderte kandidatvinduer fra ferdige segmenter og teller avvisninger per årsak, blant annet `WARMUP`, `TOO_SHORT`, `SPEED_UNSTABLE`, `EXCESSIVE_GRADE`, `VARIABLE_TERRAIN`, `MISSING_HEART_RATE`, `MISSING_SPEED`, `INSUFFICIENT_ALTITUDE`, `DATA_GAP` og `STOP_DETECTED`.

Valideringsrapporten oppgir tre andeler, hver med egen nevner:

- Andel av aktiviteten: godkjent tid med kjent høyde delt på FIT-varigheten.
- Andel etter oppvarming: samme teller delt på tid etter 600 sekunder.
- Andel av analyserbar tid: samme teller delt på tid etter oppvarming, minus stopp, stabilisering og datagap over 5 sekunder.

Hastighetsintervallene er halvåpne og overlapper ikke: under 9, 9–10, 10–11, 11–12, 12–13, 13–14, 14–15, 15–16 og 16 km/t eller høyere.

Lav segmentdekning alene klassifiseres ikke som feil. Rapporten skiller manglende høyde eller puls, datagap og GPS-spikes fra økter som ellers varierer i fart eller terreng.

## Lagring

Beregning, lagring, lesing og validering er skilt.

- Beregning: `identify_steady_running_segments` kan fortsatt brukes uten database.
- Lagring: `calculate_and_store_segments` i `backend/app/services/steady_running_segment_store.py`.
- Lesing: `get_segment_state` og `get_segments`.
- Validering: `backend/scripts/validate_steady_running_segments.py` er fortsatt skrivebeskyttet og lagrer ikke segmenter.

### Tabeller

`steady_running_segment_state` har én rad per aktivitet. `activity_id` er `String(255)`, samme type som `activities.activity_id`, og slettes med aktiviteten.

Feltene er `algorithm_version`, `source_hash`, `parameter_hash`, `calculated_at`, `status`, `segment_count`, `grade_unknown_count`, `approved_duration_seconds`, `approved_distance_m`, `diagnostics_json`, `last_attempt_at`, `last_error` og `last_attempt_status`.

`steady_running_segments` har én rad per identifisert segment, både godkjente segmenter og segmenter med ukjent høyde. `grade_unknown` skiller dem. Hastighet lagres som `mean_speed_mps`. `mean_speed_kmh` og `pace_seconds_per_km` beregnes ved lesing med de eksisterende konverteringsfunksjonene. Øvrige målefelt følger `SteadyRunningSegment`.

Unik nøkkel er `(activity_id, segment_index)`. Indekser finnes for `activity_id`, `mean_speed_mps` og kombinasjonen `(mean_speed_mps, grade_unknown)` for senere søk etter sammenlignbare segmenter.

Alembic-revisjonen er `e8c4a91b7d20`. Oppgradering og nedgradering er testet på testdatabase. Migreringen skal ikke kjøres mot produksjonsdatabasen som en del av denne endringen.

### Hash og versjon

Et lagret resultat gjenbrukes bare når `source_hash`, `parameter_hash` og `algorithm_version` alle er uendret.

`source_hash` dekker aktivitetstype og de normaliserte feltene `timestamp`, `speed`, `heart_rate`, `distance`, `altitude`, `cadence` og `temperature`. Før hashing blir tidssoner gjort om til UTC, verdier konvertert til tall, NaN og infinity behandlet som manglende, kolonnene satt i fast rekkefølge, radene sortert kronologisk og dupliserte tidsstempler redusert til siste rad, slik beregningsmotoren gjør. Aktivitetsnavn, GPS-koordinater og annen metadata inngår ikke.

`parameter_hash` dekker tersklene i `algorithm_parameters()`, inkludert segmentlengde, oppvarming, hastighetsgrenser, hastighetsvariasjon, stigningsgrenser, dekningskrav, gap-håndtering og glatting, samt listen over løpstyper. Konstantene er ikke duplisert i lagringstjenesten.

`algorithm_version` leses fra `ALGORITHM_VERSION` i beregningsmodulen.

### Status

Utfallet av ett kall er `CALCULATED`, `CACHE_HIT`, `RECALCULATED`, `NO_VALID_SEGMENTS`, `MISSING_FIT_DATA`, `NOT_APPLICABLE` eller `FAILED`.

`status` beskriver det lagrede resultatet: `CALCULATED`, `NO_VALID_SEGMENTS`, `NOT_APPLICABLE`, `MISSING_FIT_DATA`, `STALE` eller `FAILED`. `last_attempt_status` beskriver siste forsøk og kan avvike fra `status`.

Et gyldig resultat uten godkjente segmenter lagres som `NO_VALID_SEGMENTS` og gjenbrukes. Manglende FIT-data lagres som `MISSING_FIT_DATA`, ikke som null segmenter. Segmenter med ukjent høyde lagres, men telles ikke som godkjente.

`get_segments` returnerer bare gjeldende resultater. Foreldede rader kan ligge igjen i databasen, men presenteres ikke som oppdaterte.

### Invalidering og transaksjon

Ny beregning skjer når aktiviteten ikke er beregnet før, når kildedata, parametere eller algoritmeversjon er endret, eller når `force=True`.

Selve segmentberegningen kjøres før skrivetransaksjonen. I samme transaksjon slettes tidligere segmenter for aktiviteten, nye segmenter settes inn, og tilstand og diagnostikk oppdateres. Feil ruller transaksjonen tilbake. Et mislykket forsøk oppdaterer deretter bare forsøksfeltene.

Hvis kilden er uendret og ny beregning feiler, beholdes forrige vellykkede resultat som gjeldende. Hvis kilden er endret og ny beregning feiler, settes `status` til `STALE`. Tidligere segmentrader slettes ikke av den feilen.

Kall for samme aktivitet serialiseres i prosessen. Før skriving leses tilstanden på nytt, slik at en eldre beregning ikke overskriver et nyere resultat og parallelle kall ikke lager duplikater.

Ved cache hit kjøres ikke segmenteringsalgoritmen, og det utføres ingen `INSERT`, `UPDATE` eller `DELETE`.

### Historisk oppbygging

`backend/scripts/rebuild_steady_running_segments.py` bygger segmenter for utendørs løp i et lukket datointervall. Dry-run er standard. Permanent lagring krever `--apply`. Jobben leser lokal Parquet, gjør ingen Garmin-kall og bruker `calculate_and_store_segments`.

Aktiviteter leses med keyset-paginering, sortert på starttid og `activity_id`. Bare nødvendige kolonner hentes. Hver aktivitet gir høyst ett Parquet-oppslag. Teknisk lesefeil registreres som feil, ikke som manglende FIT-data.

Hver jobb har en egen identitet: jobbtype, startdato, sluttdato, scope `FULL_RANGE` eller `SINGLE_ACTIVITY`, eventuell `activity_id`, algoritmeversjon og parameterhash. Batchstørrelse og `--max-batches` er kjøringsparametre og kan endres ved gjenopptakelse. Sjekkpunktet ligger i `SyncState` med en deterministisk nøkkel som starter med `steady_segment_rebuild:`. Uavhengige jobber, også to datointervaller eller to enkeltaktiviteter, beholder hver sin fremdrift. En enkeltaktivitetsjobb overskriver ikke sjekkpunktet til en historisk periodejobb.

Sjekkpunktet oppdateres etter hver batch og inneholder identiteten, siste ferdigbehandlede aktivitet, tellere og utestående feil. `--resume` fortsetter bare et sjekkpunkt med samme jobbidentitet og beregningskonfigurasjon. Ved avvik avvises gjenopptakelsen, de avvikende verdiene oppgis, og eksisterende sjekkpunkt og lagrede segmenter beholdes. Endret algoritmeversjon eller parameterhash krever en ny kjøring. Et eldre sjekkpunkt med nøkkelen `steady_segment_rebuild` mangler entydig scope og slettes ikke automatisk. `--resume` avviser det.

`--dry-run` kan ikke kombineres med `--apply`, `--resume` eller `--reset-checkpoint`. `--resume` kan ikke kombineres med `--reset-checkpoint`. Valideringen skjer før databasen åpnes for skriving. Dry-run åpner databasen skrivebeskyttet, endrer ikke sjekkpunkt, segmenter, jobblås eller Parquet, og kjører ikke segmentalgoritmen. En beskyttet rapportfil kan fortsatt skrives med `--output-json`.

`--reset-checkpoint` krever `--start` og `--end`, og `--activity-id` når jobben gjelder én aktivitet. Nullstillingen tar samme lås som ordinær oppbygging og avvises hvis en aktiv jobb har gyldig lås. Den sletter bare sjekkpunktet for den valgte jobbidentiteten. Lagrede segmenter, andre jobbers fremdrift og øvrige `SyncState`-rader beholdes.

`--list-checkpoints` er skrivebeskyttet og viser bare sjekkpunkter for historisk segmentoppbygging: jobbidentitet, datointervall, scope, eventuell aktivitet, status, algoritmeversjon, antall ferdigbehandlede aktiviteter, utestående feil, sist oppdatert, og om jobben kan gjenopptas med gjeldende algoritme.

Konkurrerende skrivejobber stoppes med låsen `steady_segment_rebuild`. Hvis en kjøring mister låseeierskapet, stopper den før videre skriving. Ctrl+C lar siste fullførte batch stå i sjekkpunktet.

Kjør fra `backend` i PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts\rebuild_steady_running_segments.py --list-checkpoints
.\.venv\Scripts\python.exe scripts\rebuild_steady_running_segments.py --start 2008-01-01 --end 2026-12-20 --dry-run
.\.venv\Scripts\python.exe scripts\rebuild_steady_running_segments.py --start 2026-06-01 --end 2026-06-07 --apply --max-batches 2
.\.venv\Scripts\python.exe scripts\rebuild_steady_running_segments.py --start 2008-01-01 --end 2026-12-20 --apply
.\.venv\Scripts\python.exe scripts\rebuild_steady_running_segments.py --start 2008-01-01 --end 2026-12-20 --apply --resume
.\.venv\Scripts\python.exe scripts\rebuild_steady_running_segments.py --start 2026-06-01 --end 2026-06-07 --activity-id 123456789 --apply --resume
.\.venv\Scripts\python.exe scripts\rebuild_steady_running_segments.py --start 2008-01-01 --end 2026-12-20 --reset-checkpoint
.\.venv\Scripts\python.exe scripts\rebuild_steady_running_segments.py --start 2026-06-01 --end 2026-06-07 --activity-id 123456789 --reset-checkpoint
```

### Ordinær synkronisering

Automatisk segmentberegning kjøres etter at aktivitetsgrunndata og normaliserte FIT-data er lagret, og etter at ordinære metrikker er forsøkt. Det gjelder både vanlig aktivitetssynk og senere FIT-nedlasting for eksisterende aktiviteter. Beregningen leser Parquet med `allow_raw_materialize=False` og bruker `calculate_and_store_segments` med `force=False`. Samme `source_hash` og parameterhash gjenbruker lagret resultat.

Bare utendørs løp i `RUNNING_TYPE_KEYS` behandles. Tredemølle, sykling, svømming, styrke og andre typer hoppes over. Nye og oppdaterte løp, løp som nettopp har fått FIT-data, og løp som venter på nytt forsøk, tas med. En synk uten nye Garmin-aktiviteter kan fortsatt behandle ventende forsøk. Høyst fem eldre retry-aktiviteter behandles per synk, og nye aktiviteter prioriteres. Ordinær synk starter ikke historisk masseberegning.

Hver aktivitet beregnes i en egen prosess med samme isolasjon og tidsfrist som metrikkberegningen, men med egen resultatstatus. Segmenttiden inngår ikke i metrikkfristen. En segmentfeil ruller ikke tilbake lagrede aktiviteter eller ordinære metrikker, sletter ikke tidligere vellykkede segmenter og stopper ikke resten av synken. Timeout, midlertidig databasefeil, Parquet-lesefeil og uventet beregningsfeil kan forsøkes på nytt, med høyst tre forsøk. `NO_VALID_SEGMENTS` gir ikke retry. `MISSING_FIT_DATA` venter til FIT-data finnes.

Synkresultatet får seksjonen `steady_running_segments` med `activities_checked`, `calculated`, `recalculated`, `cache_hits`, `no_valid_segments`, `missing_fit_data`, `failed`, `timed_out`, `pending_retry`, `approved_segments`, `grade_unknown_segments`, `approved_duration_seconds`, `approved_distance_m` og `elapsed_seconds`. Hvis segmentanalysen er ufullstendig, settes `segment_analysis_incomplete`. Coaching-confidence senkes ikke av isolerte segmentfeil, fordi segmentene ikke inngår i coachingens beslutningsgrunnlag.

Historisk rebuild er fortsatt en egen, eksplisitt jobb. Den og ordinær synk skriver samme lagrede resultat for samme FIT-serie og algoritmeversjon. Rebuild bruker egne sjekkpunkter og lås, og startes ikke av synken.

### Målt inkrementell synk

Ett syntetisk utendørsløp på 20 minutter. Tidene er enkeltmålinger. Prosessoppstart dominerer den samlede ekstratiden.

| Steg | Første beregning | Cachetreff |
| --- | ---: | ---: |
| FIT-lesing | 0,013 s | 0,012 s |
| Hash | 0,003 s | 0,003 s |
| Segmentberegning | 0,022 s | 0,000 s |
| Lagring | 0,009 s | 0,000 s |
| Arbeid i barneprosessen | 0,119 s | 0,084 s |
| Samlet med prosessisolasjon | 0,968 s | 0,897 s |

### Målt historisk oppbygging

Syntetiske utendørsløp på 20 minutter, batchstørrelse 25. Tidene er enkeltmålinger. Maksimalt minne er prosessens `ru_maxrss`.

| Aktiviteter | Første beregning | Andre kjøring | 5 % endret | Dry-run | Maks RSS |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 25 | 0,837 s | 0,155 s | 0,190 s | 0,139 s | 223 MB |
| 100 | 3,145 s | 0,654 s | 0,754 s | 0,579 s | 260 MB |
| 250 | 8,435 s | 1,773 s | 2,122 s | 1,679 s | 336 MB |

Andre kjøring ga bare cachetreff. 5 % endrede aktiviteter var 1, 5 og 12. Dry-run kjørte ikke segmentalgoritmen.

### Målt lagringstid

Én syntetisk serie per størrelse, flat fart 3,0 m/s. Hash er median av tre kjøringer. Segmenttid er median av tre direkte kjøringer av algoritmen. Lagringstidene er enkeltmålinger.

| Records | Hash | Segmentberegning | Første lagring | Cache hit | Reberegning | Lesing |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 5 000 | 0,0043 s | 0,2668 s | 0,2824 s | 0,0051 s | 0,2769 s | 0,0005 s |
| 20 000 | 0,0076 s | 1,2580 s | 1,2791 s | 0,0100 s | 1,2764 s | 0,0009 s |
| 50 000 | 0,0153 s | 3,3406 s | 3,3348 s | 0,0173 s | 3,3286 s | 0,0016 s |

Cache hit utførte 0 skrivende SQL-setninger i alle tre målingene. Hashingen er liten sammenlignet med segmentberegningen. Cache hit følger hashen, ikke en ny segmentberegning.

## Begrensninger

- Terskler er heuristikker.
- Historisk oppbygging lagrer segmenter. Pulssammenligning ved standardisert fart leser de lagrede segmentene, men beregner dem ikke på nytt.
- Glatting kan dempe svært korte fartsendringer.
- Tidsserier med hull eller manglende høyde gir færre godkjente segmenter.
- Kandidatgitteret er 30 sekunder. Resttid kortere enn 180 sekunder etter siste gyldige slutt blir ikke et eget segment.

Syntetisk kjøretid i én måling etter denne endringen: 5 000 records 0,29 s, 20 000 records 1,30 s, 50 000 records 3,42 s. Forrige versjon brukte 0,18 s, 0,80 s og 2,09 s på de samme seriene. Godkjent tid på de lange jevne ytelsesseridene var uendret.

## Puls ved standardisert løpsfart

`GET /api/analysis/personal/segment-hr-trend` sammenligner medianpuls ved 9–16 km/t mellom to like, ikke-overlappende perioder. Standardvinduet er 42 fullførte kalenderdager. `window_days` kan være 28, 42, 90 eller 180. Referansedagen inngår ikke. Periodene bruker aktivitetens lokale dato.

Tjenesten leser `activities`, `steady_running_segment_state` og `steady_running_segments`. Den leser ikke FIT-filer, kaller ikke Garmin, beregner ikke segmenter på nytt og skriver ikke til databasen. `GET` starter ingen rebuild. Lagret `source_hash` kontrolleres ikke mot FIT ved hvert oppslag. Foreldede rader holdes ute når lagret status, algoritmeversjon eller parameterhash ikke matcher gjeldende implementasjon.

Et segment inngår bare når aktiviteten er utendørs løping, tilstanden er `CALCULATED` med gjeldende versjon og parameterhash, høyden er kjent, hastighet og puls er gyldige, absolutt gjennomsnittsstigning er høyst 1,0 %, pulsdekningen er minst 90 % og hastighetsdekningen er minst 95 %. Hver målhastighet har toleranse `SPEED_TOLERANCE_KMH = 0,2`. Hastighet lagres i m/s og konverteres med eksisterende funksjoner.

Aggregeringen skjer i to trinn. Først får hver aktivitet én observasjon per hastighetsintervall: median segmentpuls, median faktisk fart, median stigning, samlet varighet og antall segmenter. Deretter er periodeverdien medianen av aktivitetsobservasjonene, med MAD for puls, antall unike aktiviteter, antall segmenter og samlet varighet. En lang økt med mange segmenter får dermed ikke større vekt enn en kort økt i samme intervall.

`delta_hr_bpm` er medianpuls i siste periode minus medianpuls i foregående periode. Negativ verdi betyr lavere observert puls nå. Ved utilstrekkelig grunnlag eller når median faktisk fart avviker mer enn 0,2 km/t, er endringen `null`.

Kvaliteten bruker antall unike aktiviteter i den svakeste perioden: under 3 `INSUFFICIENT_DATA`, 3–4 `LOW`, 5–7 `MODERATE`, 8 eller flere `GOOD`. Dette er operative heuristikker. Stor pulsspredning (MAD minst 6 slag) eller stigningsforskjell over 0,5 prosentpoeng nedgraderer ett nivå. Temperatur vurderes separat og nedgraderer pulskvaliteten bare når temperaturgrunnlaget er tilstrekkelig. Årsakene returneres i `quality_reasons`.

### Temperaturgrunnlag

Pulsanalysen bruker lufttemperatur fra Frost, MET eller Open-Meteo når `activities.weather_source` er `met_frost`, `met_locationforecast` eller `open_meteo` og `Activity.temperature` er gyldig. Den kilden klassifiseres som `EXTERNAL_WEATHER`. Frost brukes først når klient-ID er satt. Stasjonen må ligge innenfor 40 km, og observasjonen må være høyst 90 minutter fra aktivitetstidspunktet. Stasjoner mer enn 400 høydemeter unna aktiviteten brukes ikke. Stasjoner 20–40 km unna brukes bare når høydeforskjellen er høyst 250 m. MET locationforecast brukes bare når Frost ikke gir verdi, været ligger høyst 90 minutter fra aktiviteten, og tidspunktet ikke er historisk. Open-Meteo brukes som historisk reserve når Frost mangler stasjonsdata for tid og sted, også da innenfor 90 minutter. GPS-punkter utenfor aktivitetsvinduet forkastes, og et værpunkt brukes bare når nærmeste GPS-punkt er høyst 15 minutter unna. Innendørsaktiviteter får ikke utendørsvær. Temperaturer fra ulike kilder midles ikke i samme aktivitet.

Når dokumentert værtemperatur mangler, brukes lagret segmenttemperatur fra FIT, `steady_running_segments.mean_temperature`. Den verdien er det vektede gjennomsnittet av FIT-serien inne i segmentet og klassifiseres som `FIT_RECORDED`. FIT-feltet har ingen dokumentert sensoridentitet og behandles som usikker kilde. Garmin-listetemperatur og aktivitetstemperatur uten lagret værkilde brukes ikke som analysetemperatur.

Værsynken lagrer `weather_source` bare når Frost, MET eller Open-Meteo leverer en gyldig lufttemperatur. Vind eller andre felt uten lufttemperatur merker ikke en eksisterende Garmin-temperatur som verifisert. Garmin-temperatur alene stopper ikke henting fra Frost eller MET. En senere aktivitetsliste overskriver ikke temperatur når værkilden er lagret. Værsynken henter Frost/MET for aktiviteter i den valgte perioden som mangler lagret værkilde, også når en tidligere værsynk allerede har passert datoen. Aktiviteter utenfor den synkede perioden får kilden når en senere synk dekker datoen. Analysen henter ikke vær selv og beregner ikke segmenter på nytt.

Når både FIT-temperatur og aktivitetstemperatur finnes, beregnes absolutt forskjell. Under 3 °C gir ingen avviksmarkering, 3–6 °C gir `MODERATE_SOURCE_DIFFERENCE`, og over 6 °C gir `LARGE_SOURCE_DIFFERENCE`. Dette er diagnostiske terskler. Feltene midles ikke. Gyldig temperatur er et endelig tall fra −40 °C til 60 °C. 0 °C og negative verdier innenfor grensen er gyldige. `None`, NaN, infinity og verdier utenfor grensen telles ikke.

Dekningen beregnes per unik aktivitet i samme hastighet og periode som pulsanalysen. Flere segmenter fra samme aktivitet teller én gang. Responsen inneholder `temperature_activity_count`, `temperature_coverage_pct`, `median_temperature_c`, `temperature_mad_c`, `temperature_source_counts`, `temperature_quality` og `temperature_quality_reasons`.

Temperaturkvaliteten er en operativ heuristikk, adskilt fra pulskvaliteten: `GOOD` krever minst 80 % dekning og minst 5 aktiviteter med gyldig temperatur, `MODERATE` minst 60 % og minst 3, `LOW` betyr noen temperaturdata med for lav dekning, og `MISSING` betyr ingen gyldige temperaturdata. `LARGE_SOURCE_DIFFERENCE` nedgraderer temperaturkvaliteten ett nivå, men ikke lavere enn `LOW` så lenge gyldige målinger finnes. Manglende temperatur gjør ikke observerte pulsverdier ugyldige.

Temperaturforskjell over 8 °C mellom periodene gir `TEMPERATURE_DIFFERENCE` og nedgraderer pulskvaliteten ett nivå bare når begge perioder har minst `MODERATE` temperaturkvalitet og samme dominerende kilde. Ellers settes `INSUFFICIENT_TEMPERATURE_DATA` og eventuelt `TEMPERATURE_SOURCE_MISMATCH`. Registrert FIT-temperatur gir `TEMPERATURE_SOURCE_UNCERTAIN`. Dokumentert Frost/MET-temperatur gjør det ikke. Manglende målinger tolkes ikke som like temperaturforhold, og analysen konkluderer ikke med at temperaturen forårsaket pulsendringen.

Målt responstid på filbasert SQLite med syntetiske segmenter, åtte segmenter per aktivitet, alle datoer innenfor de to 42-dagersvinduene, median av fem kjøringer etter én oppvarming, Python 3.12:

| Segmenter | Median | SELECT-spørringer |
| ---: | ---: | ---: |
| 1 000 | 12 ms | 3 |
| 10 000 | 139 ms | 3 |
| 50 000 | 644 ms | 3 |

Spørringsplanen bruker eksisterende indekser for aktivitetstype, segmenttilstand og `activity_id`. Nye indekser ble ikke lagt til. Målet under 500 ms ved 10 000 segmenter ble nådd under disse forholdene.

## Aerob utvikling over tid

`GET /api/analysis/personal/segment-hr-history` grupperer de samme lagrede segmentene per fullført kalendermåned. `months` kan være 3, 6, 12, 24 eller 36, standard 12. Valgfri `day` er referansedato. Inneværende måned og senere observasjoner inngår ikke. Aktivitetens lokale dato avgjør måneden.

Innlesingen er den samme som for toperiodersammenligningen: én spørring for aktiviteter og én for segmenter, uten FIT, Garmin eller ny beregning. Historikken kaller ikke `segment_hr_trend` per måned. Terskler for fart, stigning, dekning, algoritmeversjon og parameterhash er uendret.

Hver aktivitet gir én observasjon per hastighet. Månedens median, MAD og kvartiler beregnes på aktivitetsnivå. Manglende måneder returneres med tomme verdier, ikke nullpuls. Under 3 aktiviteter er `INSUFFICIENT_DATA`. Stor pulsspredning nedgraderer ett nivå. Temperatur og stigning returneres som kontekst og korrigerer ikke pulsen. Hvert månedspunkt bruker samme temperaturvurdering som toperiodersammenligningen og returnerer `temperature_activity_count`, `temperature_coverage_pct`, `temperature_quality` og `temperature_source_counts`.

For historikk på minst seks måneder sammenlignes median på aktivitetsnivå i de første tre fullførte månedene med de siste tre. Periodene skal ikke overlappe. Samme krav til datagrunnlag, faktisk fart og temperaturdekning som i toperiodersammenligningen gjelder. Tre måneders visning gir ingen slik oppsummering.

Målt responstid for 12 måneders historikk, filbasert SQLite, åtte segmenter per aktivitet innenfor de siste 12 fullførte månedene, median av fem kjøringer etter oppvarming:

| Segmenter | Median | SELECT-spørringer |
| ---: | ---: | ---: |
| 1 000 | 13 ms | 3 |
| 10 000 | 146 ms | 3 |
| 50 000 | 682 ms | 3 |

Antall SQL-spørringer er uavhengig av historikklengden.
