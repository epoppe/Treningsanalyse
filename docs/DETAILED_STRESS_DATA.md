# Detaljerte Garmin-stressmålinger

Denne leveransen lagrer Garmins intradag-stressserie. Den endrer ikke eksisterende døgnaggregater, readiness eller treningsanalyser.

## Datakilde

Ordinær stress-synk og historisk etterfylling bruker samme Garmin-kall:

`GET /wellness-service/wellness/dailyStress/{date}`

`stressValuesArray` ble tidligere bare brukt til å beregne minutter i hver stress-sone. Tidsserien lagres nå i det eksisterende feltet `stress.detailed_stress_data`. Det gjøres ikke et ekstra Garmin-kall per dato.

## JSON-format

```json
{
  "schema_version": 1,
  "source": "GARMIN_DAILY_STRESS",
  "calendar_date": "2026-12-20",
  "timestamp_unit": "epoch_ms",
  "sample_count": 4,
  "valid_sample_count": 3,
  "negative_status_count": 1,
  "duplicate_conflict_count": 0,
  "coverage_status": "complete",
  "samples": [
    [1797724800000, 18],
    [1797724980000, 24],
    [1797725160000, -1],
    [1797725340000, 42]
  ]
}
```

Rå Garmin-respons, bruker-id og andre personidentifikatorer lagres ikke.

## Tidsstempler

Garmin-tidsserien bruker epoch-millisekunder. Dette er samme enhet som eksisterende `_compute_stress_buckets()` allerede bruker når intervallet utledes med `/ 60000`. Live-verifisering mot Garmin 23. desember 2026 for én kalenderdag viste `stressValuesArray` med 480 rader à `[tidsstempel, verdi]`, 13-sifrede tidsstempler og 180000 ms mellom punktene den dagen. Implementasjonen hardkoder ikke dette intervallet.

Originale tidsstempler beholdes. Konvertering til lokal kalenderdato bruker `ACTIVITY_TIMEZONE` (`Europe/Oslo`) og tar hensyn til sommer-/vintertid. Målinger forkastes ikke bare fordi UTC-datoen avviker fra Garmins kalenderdato. Døgn kan ha 23 eller 25 timer, og antall målepunkter er ikke fast.

## Garmin-statusverdier

- Gyldig stress: `0` til `100` inklusive. `0` og `100` beholdes.
- Negative verdier beholdes som Garmin-status. De telles ikke som gyldig stress og ikke som stress lik null.
- Verdier over `100`, `NaN`, `Infinity`, manglende tall og ugyldige tidsstempler lagres ikke.
- Det antas ikke hva hver negativ statuskode betyr.

## Duplikater og sortering

Målingene sorteres kronologisk. Ved samme tidsstempel:

1. Gyldig stressverdi går foran negativ status.
2. Ellers beholdes siste verdi i den mottatte rekkefølgen.

Motstridende duplikater telles i `duplicate_conflict_count`. Det interpoleres ikke.

## Datakvalitet

`detailed_day_coverage_pct` er antall dager med lagret tidsserie delt på antall dager med stressaggregater.

- Ett målepunkt gir detaljdag, men ikke full dekning.
- Inneværende lokal dag rapporteres som `partial`.
- Historisk dag med utledet måleintervall og uten store hull rapporteres som `complete`.
- Når intervall ikke kan utledes, er status `unknown`.
- Stort hull betyr større enn både tre ganger observert medianintervall og 30 minutter.

`valid_sample_share_pct` er andelen gyldige målepunkter, ikke dagsdekning.

## Ordinær synkronisering

Nye dager får både aggregater og detaljserie. Inneværende og forrige lokale dag kan kompletteres ved senere synk. Tom eller ufullstendig respons overskriver ikke en eksisterende tidsserie. Overlapp slås sammen deterministisk med samme duplikatregler.

Eksisterende felt `stress_level`, `total_time`, `stress_time`, `rest_time`, `low_stress_time`, `medium_stress_time` og `high_stress_time` beregnes fortsatt av `_compute_stress_buckets()`.

## Historisk etterfylling

Ordinær `last_synced_date` hopper over dager som allerede har aggregater. Derfor finnes en egen, eksplisitt etterfylling:

- Nedre grense er `2020-01-01`, samme historiske gulv som ordinær stress-synk.
- Etterfyllingen er uavhengig av HRV-grensen i 2023.
- Den endrer ikke `sync_state.stress.last_synced_date`.
- Standard batch er 30 kalenderdager, konfigurerbar opp til 90.
- Kallene er sekvensielle.
- Jobben stopper kontrollert ved HTTP 429, utløpt autentisering eller gjentatte tekniske feil.
- Nettverksfeil registreres ikke som permanent manglende helsedata.

Appen starter ikke hele historikken automatisk.

### Start etter installasjon

1. Start backend og frontend som vanlig.
2. Åpne synkroniseringspanelet.
3. Velg eventuelt fra- og til-dato.
4. Trykk **Hent manglende stressdetaljer**.

API:

```http
GET /api/sync/stress-details/coverage
POST /api/sync/stress-details/backfill?start_date=2020-01-01&end_date=2026-12-23&batch_size=30
GET /api/sync/status/{job_id}
```

Uten datoer brukes 2020-01-01 til i dag. Avbrutt jobb kan startes på nytt; dager som allerede har komplett tidsserie hoppes over.

## Feilhåndtering

| Situasjon | Håndtering |
|---|---|
| Ingen målinger hos Garmin | Telles som utilgjengelig. Eksisterende data beholdes. |
| Midlertidig API-feil | Telles som feil. Dagen merkes ikke som permanent mangler. |
| HTTP 429 | Jobben stopper med `rate_limit`. |
| Utløpt autentisering | Jobben stopper med `auth`. |
| Ugyldig serie | Ugyldige punkter fjernes. Tom serie overskriver ikke lagrede data. |
| Allerede komplett dag | Hoppes over ved gjentatt etterfylling. |

## Lagringsbehov

Observert på én live Garmin-dag: 480 punkt. Hvis samme frekvens holder, blir ett år om lag 480 × 365 punkt. Hvert punkt lagres som `[epoch_ms, verdi]`, om lag 24–32 byte JSON, altså rundt 5,6 MB per år pluss metadata per dag. Dette er et estimat fra én observert dag, ikke et fast døgnkrav.
