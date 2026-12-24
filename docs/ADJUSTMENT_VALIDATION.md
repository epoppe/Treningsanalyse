# Validering av prestasjonsjustering

Kronologisk validering ligger allerede i temperatur-, stignings- og kombinerte justeringstjenestene. Aktiviteter deles på kalenderdag. Senere aktiviteter brukes ikke til å estimere modellen som testes.

En modell som ikke forbedrer hold-out-sammenligningen, forblir diagnostisk.

Syntetiske tester dekker nullkorreksjon ved referanseforhold, kjent temperatureffekt, asymmetrisk stigning, Shapley-sum, manglende ekvivalent fart, sammenblandet temperatur og tid, valg av høydevindu og pulsforsinkelse.

Kjørbar kontroll mot lokal database:

```text
backend/.venv/Scripts/python.exe backend/scripts/validate_performance_adjustments.py
```

Skriptet er skrivebeskyttet. Det konstruerer ikke personlige koeffisienter.

## Faktisk datagrunnlag

Tallene under er telt i den lokale treningsdatabasen 24. desember 2026. En aktivitet med mange FIT-punkter telles som én aktivitet.

- Løpeaktiviteter: 1137
- Med puls: 1115
- Med hastighet: 1137
- Med distanse: 1137
- Med høydesammendrag: 297
- Med aktivitetstemperatur: 208
- Med luftfuktighet: 132
- Med vindstyrke: 136
- Med vindretning: 133
- Med dokumentert værkilde: 0
- Aktivitetsdager: 949
- Stabile løpssegmenter: 0
- Geografiske segmenter: 0
- FIT-aktiviteter: 896
- FIT med GPS: 472
- FIT med puls: 883
- FIT med hastighet: 679
- FIT med høyde: 561
- FIT med temperatur: 446
- Aktiviteter med lokal stigning over 100 m: 554

Aktivitetstemperatur finnes bare i 2024–2026. Alle 208 løp med temperatur har `weather_condition = garmin_list` og mangler `weather_source`.

Parret aktivitetstemperatur og FIT-temperatur: 207 aktiviteter. Median absolutt avvik 8,2 °C. 64,7 prosent avviker minst 3 °C, og 59,9 prosent minst 6 °C. Kildene blandes ikke.

Temperatur × hastighet har observasjoner hovedsakelig under 12 km/t. Celler med 12 km/t og varmere vær har få aktiviteter.

Lokal medianstigning ligger oftest mellom −1 og +1 prosent. Motbakke og utforbakke har færre aktiviteter, særlig ved høyere fart.

Korrelasjon mellom temperatur og luftfuktighet blant 132 løp er om lag −0,28. Luftfuktighet er ikke lagt inn som korreksjon.

## Modellstatus

Eksisterende temperatur- og stigningsmodeller leser lagrede stabile segmenter. Når tabellen er tom, er status `INSUFFICIENT_DATA`. Personlige koeffisienter rapporteres derfor ikke.

Temperaturjustering aktiveres heller ikke uten dokumentert lufttemperatur.

Reell validering krever lagrede stabile løpssegmenter og dokumentert temperaturkilde. Når dette mangler, rapporteres status og dekning uten å konstruere personlige koeffisienter.

## Ytelse

Målt 24. desember 2026 mot lokal FastAPI på `127.0.0.1:8000`, Windows, SQLite og FIT-parquet. Backend var nystartet.

- Cachet `GET /api/analysis/adjustments/overview`: 43 ms.
- Cachet `GET /api/analysis/adjustments/coverage`: 20 ms.
- `GET /api/activities/23340615979/adjustments`: 58 ms.
- Simulator: 17 ms.
- Første oversikt uten FIT-skanning: 671 ms i en måling og 4907 ms i en senere måling mens andre forespørsler pågikk.
- Første dekning med FIT-parquet: 3959 ms.

Målene under 150 ms for cachet oversikt, under 200 ms for cachet aktivitetsjustering og under 100 ms for simulator ble nådd. Første lasting nådde ikke 150 ms. Tidsserieberegning for 20 000 punkter ble ikke målt, fordi justerte tidsserier ikke er aktivert.
