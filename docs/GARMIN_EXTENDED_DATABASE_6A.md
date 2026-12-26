# 6A – Utvidet Garmin-database og historisk dekning

Denne leveransen utvider datainnhenting, lagring, kildeidentifikasjon og dekningskontroll. Den legger ikke til nye fysiologiske analyser eller treningsanbefalinger.

## Oppgradering av eksisterende database

Fra `backend/`:

```powershell
.\.venv\Scripts\python.exe -c "from app.database.session import engine; from app.config import settings; from app.database.migrations import run_migrations; print(run_migrations(engine, settings.DATABASE_URL))"
```

Migreringen `b7e1c4a92d10` er additiv. Den oppretter `garmin_health_timeseries`, `garmin_daily_wellness` og `garmin_history_checkpoints`, og endrer delindeksen for manglende Training Effect slik at `0.0` ikke lenger regnes som manglende.

Ta sikkerhetskopi av SQLite-filen før oppgradering. Desktop-databasen ligger under `TRAININGSANALYSE_DATA_DIR`.

## Datatyper

| Datatype | Garmin-metode / endepunkt | Enhet | Lagring | Kall per dag |
|---|---|---|---|---|
| Stress gjennom døgnet | `dailyStress/{date}` | 0–100 | `stress.detailed_stress_data` | 1, samme som aggregat |
| Døgnpuls | `dailyHeartRate/{username}?date=` | bpm | `garmin_health_timeseries.heart_rate_day` | 1, samme som hvilepuls |
| Nattlig HRV | `/hrv-service/hrv/{date}` | ms | aggregat i `hrv` + `hrv_night` | 1 |
| Skritt | usersummary + `dailySummaryChart` | skritt | `garmin_daily_wellness` + `steps_interval` | 2 |
| Søvnforløp | `dailySleepData` | fase | `sleep_stages` + `sleep_timeline` | 1 ekstra når aggregat allerede hentes fra usersummary |
| Intensitetsminutter | usersummary / `daily/im/{date}` | minutter | `garmin_daily_wellness` | 0–1 |
| Respirasjon | `daily/respiration/{date}` | åndedrag/min | `respiration_day` | 1 |
| SpO2 | `daily/spo2/{date}` | prosent | `spo2_day` | 1 |
| Training Effect | activitylist / `activity/{id}` / FIT-session | 0.0–5.0 | `activities.total_training_effect` og `total_anaerobic_training_effect` | 0 lokalt, 1 ved manglende felt |
| Eksplisitt EPOC | kun feltet `epoc`/`EPOC` | dokumentert kildeenhet | `activities.epoc` | 0 ekstra; samme summary-kall som TE |

Live-innhenting 23. desember 2026 for én kalenderdag bekreftet `heartRateValues`, `hrvReadings`, `sleepLevels`, `respirationValuesArray`, `spO2HourlyAverages`, steg-chart og intensittsminutter. Historisk dekning for hele arkivet er ikke lastet ned i denne leveransen.

## Training Effect og EPOC

Gyldig Training Effect er 0.0–5.0. Verdien 0.0 er en måling, ikke et hull.

Live-verifisering 23. desember 2026:
- Aktivitetslisten leverer `aerobicTrainingEffect`.
- `activity-service/activity/{id}` summaryDTO utelater ofte `aerobicTrainingEffect` og leverer `trainingEffect` sammen med separat `anaerobicTrainingEffect`.
- For åtte nylige økter matchet summary `trainingEffect` den lagrede aerobe verdien.
- Ingen av 20 representative summary-kall inneholdt eksplisitt `epoc`/`EPOC`.

`Activity.epoc` fylles bare når kilden har eksplisitt EPOC. `activityTrainingLoad` lagres i `garmin_training_load`. Eldre verdier med ukjent opprinnelse ligger i `legacy_epoc`. Ingen av disse kopieres til `epoc`.

Hvis lokal diagnostikk viser at EPOC er tomt mens Garmin Training Load finnes, er det et gyldig resultat. Da skal det ikke startes tusenvis av EPOC-kall. Hvis bare eksplisitt EPOC er valgt, hopper historisk etterfylling over Garmin-kall og rapporterer funnet. Training Effect-etterfylling bruker samme activity-summary-kall og kontrollerer EPOC samtidig.

## Historisk etterfylling

Ordinær helsesynk henter nye detaljtyper bare for de siste 14 dagene. Eldre hull fylles bare når brukeren starter historisk etterfylling.

På synkroniseringssiden:

1. Åpne **Garmin-data og historisk dekning**.
2. Velg datatyper, datoer eller hele historikken.
3. La **Undersøk lokale data først** være på. Velg **Kun lokale datakilder** hvis ingen Garmin-kall skal brukes.
4. Trykk **Estimer Garmin-kall** før en stor jobb. Uten datoer og uten **Hele historikken** gjelder de siste 31 kalenderdagene.
5. Start, følg fremdrift i jobblisten, og bruk **Stopp nedlasting** ved behov.
6. **Fortsett nedlasting** hopper over dager som allerede har data.

Lokal diagnostikk uten Garmin-kall:

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\diagnose_garmin_extended_db.py
```

Lokal TE-etterfylling uten Garmin:

```powershell
.\.venv\Scripts\python.exe scripts\diagnose_garmin_extended_db.py --recover-local
```

`last_synced_date` blokkerer ikke historisk etterfylling når en tidligere startdato er forespurt. HRV hentes for den perioden Garmin faktisk har verdier.

## Personvern og ytelse

Rå helseverdier, tokens og komplette Garmin-svar skal ikke i ordinære logger. Dekningsrapporten returnerer aggregater, ikke tidsserier.

Lagringsestimatene i dekningsrapporten er syntetiske.
