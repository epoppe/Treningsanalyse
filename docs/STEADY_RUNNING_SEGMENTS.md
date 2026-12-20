# Stabile løpssegmenter

`identify_steady_running_segments` finner stabile løpssegmenter i én normalisert FIT-tidsserie. Funksjonen sammenligner ikke historikk og lagrer ingenting.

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

## Begrensninger

- Terskler er heuristikker.
- Segmentene lagres ikke og brukes ikke ennå i historisk sammenligning.
- Glatting kan dempe svært korte fartsendringer.
- Tidsserier med hull eller manglende høyde gir færre godkjente segmenter.
- Kandidatgitteret er 30 sekunder. Resttid kortere enn 180 sekunder etter siste gyldige slutt blir ikke et eget segment.

Syntetisk kjøretid i én måling etter denne endringen: 5 000 records 0,29 s, 20 000 records 1,30 s, 50 000 records 3,42 s. Forrige versjon brukte 0,18 s, 0,80 s og 2,09 s på de samme seriene. Godkjent tid på de lange jevne ytelsesseridene var uendret.
