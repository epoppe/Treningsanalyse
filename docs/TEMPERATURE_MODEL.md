# Temperaturmodell

Den diagnostiske modellen er beskrevet i `docs/TEMPERATURE_HR_MODEL.md`. Versjonen er `temperature-hr-v2`.

Referansetemperaturen er 10 °C. Den er en sammenligningsverdi, ikke en antatt optimal løpstemperatur.

Temperaturkilder skilles med `assess_temperature()`. Frost og MET kan brukes som lufttemperatur når `weather_source` er lagret. `garmin_list` er aktivitetsrapportert temperatur og brukes ikke automatisk som dokumentert lufttemperatur. FIT-temperatur og aktivitetstemperatur midles ikke.

Når kildene for samme aktivitet avviker mye, beholdes begge målingene og korreksjon avvises.

Luftfuktighet og vind kartlegges, men korrigerer ikke prestasjon i denne versjonen.

Lokal dekning og kildeavvik rapporteres fra den faktiske databasen i `docs/ADJUSTMENT_VALIDATION.md`.
