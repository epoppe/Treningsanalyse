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

GPS-spikes dempes når en måling både er minst 6,5 m/s og minst 2,0 m/s over lokal median. Hastighet glattes med rullerende median over omtrent 7 sekunder. Høyde glattes over omtrent 11 sekunder. Stopp er glattet hastighet under 1,0 m/s. Etter stopp kreves 20 sekunders stabilisering før et nytt segment kan starte.

## Segmentvalg

Alle terskler er foreløpige heuristikker som senere kan kalibreres mot reelle data.

- Oppvarming: første 600 sekunder utelates.
- Minste varighet: 180 sekunder.
- Største varighet: 600 sekunder.
- Vinduene er 180 sekunder og flyttes 30 sekunder når et vindu avvises.
- Gjennomsnittshastighet: 2,2–6,0 m/s.
- Variasjonskoeffisient for glattet hastighet: høyst 5 %.
- Absolutt gjennomsnittsstigning: høyst 1,5 %.
- Hastighetsdekning: minst 95 %.
- Pulsdekning: minst 90 %.
- Største sammenhengende datagap: 5 sekunder.
- Lokal stigning beregnes først når horisontal distanse er minst 20 meter.
- Absolutt lokal stigning over 3,5 % avviser segmentet som variabelt terreng.
- Høydedekning under 90 % gir ikke flat klassifisering.

Gyldige vinduer forlenges med 30 sekunder så lenge hele det sammenslåtte segmentet fortsatt er gyldig og ikke lengre enn 600 sekunder. Ferdige segmenter overlapper ikke.

Puls brukes bare til dekning, ugyldige målinger og beskrivende statistikk. Pulsdrift og pulsvariasjon påvirker ikke hvilke segmenter som velges.

## Stigning

Gjennomsnittlig netto høydeforskjell er ikke nok. Algoritmen registrerer også median lokal stigning, variasjon i lokal stigning og samlet stigning og fall. Motbakke etterfulgt av tilsvarende nedoverbakke avvises som `VARIABLE_TERRAIN` eller `EXCESSIVE_GRADE`.

Mangler høyde, returneres ellers gyldige segmenter separat i `grade_unknown_segments` med flaggene `grade_unknown` og `reduced_comparison_suitability`.

## Resultat og diagnostikk

Hvert segment har blant annet varighet, distanse, hastighet, tempo, pulsstatistikk, stigning, dekning, kvalitetsflagg og `algorithm_version` `steady-run-v1`.

Diagnostikken skiller vurderte kandidatvinduer fra ferdige segmenter og teller avvisninger per årsak, blant annet `WARMUP`, `TOO_SHORT`, `SPEED_UNSTABLE`, `EXCESSIVE_GRADE`, `VARIABLE_TERRAIN`, `MISSING_HEART_RATE`, `MISSING_SPEED`, `INSUFFICIENT_ALTITUDE`, `DATA_GAP` og `STOP_DETECTED`.

## Begrensninger

- Terskler er heuristikker.
- Segmentene lagres ikke og brukes ikke ennå i historisk sammenligning.
- Glatting kan dempe svært korte fartsendringer.
- Eldre tidsserier med hull eller manglende høyde gir færre godkjente segmenter.

Syntetisk kjøretid i én måling: 5 000 records 0,18 s, 20 000 records 0,79 s, 50 000 records 2,08 s.
