# Kvalitetskontroll av rekorder

En kandidat blir ikke rekord bare fordi verdien er best.

Statuser:

- `VERIFIED`: dokumentert test eller manuell godkjenning.
- `AUTO_ACCEPTED`: automatisk kontroll bestått.
- `REVIEW_REQUIRED`: kan være rekord, men må kontrolleres.
- `INSUFFICIENT_DATA`: nødvendig grunnlag mangler.
- `REJECTED`: kandidaten er forkastet.

Korte GPS-distanser fra 100 til 800 meter, særlig 600 meter, sendes til kontroll med mindre aktiviteten er merket som dokumentert test. GPS-beregnet 600 meter erstatter ikke en dokumentert banetest.

Vanlige flagg er `GPS_JUMP`, `LOW_GPS_COVERAGE`, `LOW_HR_COVERAGE`, `UNKNOWN_START_TYPE`, `EXCESSIVE_DOWNHILL`, `PAUSE_DETECTED`, `DISTANCE_MISMATCH`, `SENSOR_ANOMALY`, `UNREALISTIC_SPEED` og `UNCERTAIN_TIMING`.

Manuelle beslutninger lagres i `record_overrides` og beholdes ved ny analyse fordi kandidat-ID er stabil for samme aktivitet og definisjon.
