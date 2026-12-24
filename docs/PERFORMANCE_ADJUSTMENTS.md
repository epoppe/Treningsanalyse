# Justering av løpsprestasjon for temperatur og terreng

Justeringen ligger bak `/api/analysis/adjustments` og vises under Analyse, Personlig, som Temperatur og terreng.

## Arkitektur

Eksisterende modeller gjenbrukes:

- `temperature_hr_model_service.py` og `temperature_hr_adjustment_service.py`
- `grade_hr_model_service.py`
- `combined_hr_adjustment_service.py`
- `temperature_quality.py`
- mekanisk GAP i `grade_adjusted_pace.py`, som holdes adskilt fra pulsbasert ekvivalent tempo

Det nye laget i `backend/app/services/adjustments/` samler status, dekning, simulering og aktivitetsrespons. Observerte verdier skrives ikke.

GET-forespørsler starter ikke modelltrening. `POST /api/analysis/adjustments/retrain` starter en bakgrunnsjobb. En feilet jobb beholder siste lagrede snapshot.

## Formler

`temperature_effect = predicted_hr(observed_temperature, context) - predicted_hr(reference_temperature, context)`

Når den eksisterende temperaturmodellen brukes, er dette `coefficient * (observed_temperature - reference_temperature)`.

`adjusted_hr = observed_hr - temperature_effect`

Ved referansetemperatur er korreksjonen null. Residualen beholdes.

Kombinert effekt dekomponeres symmetrisk:

- temperaturbidrag `0.5 * ((f10 - f00) + (f11 - f01))`
- terrengbidrag `0.5 * ((f01 - f00) + (f11 - f10))`

Summen er `f11 - f00`.

## Status

Modellene kan være `INSUFFICIENT_DATA`, `DIAGNOSTIC_ONLY`, `VALIDATED` eller `ACTIVE`. En modell blir ikke aktiv bare fordi den kan beregnes.

Ekvivalent tempo vises ikke før en validert monoton sammenheng mellom hastighet og forventet puls finnes.

## Begrensninger

Manglende stabile segmenter, udokumentert temperaturkilde eller manglende felles datastøtte gir utilgjengelig korreksjon og en årsakskode.
