# Sensorkvalitet

Sensorhistorikk bygges fra lagret `device_name` og FIT-metadata når de finnes. En tidligere registrert enhet dokumenterer ikke at samme pulsbelte ble brukt senere.

Tilordning merkes `DOCUMENTED`, `INFERRED` eller `UNKNOWN`.

## Puls

Pulskontrollen bruker gyldig område 40–230 bpm og samme tidsintegrasjon som rekordberegningen. Isolerte avvik forkaster ikke aktiviteten automatisk. Originale målinger erstattes ikke med modellverdier.

Årsakskoder: `HR_DROPOUT`, `HR_SPIKE`, `HR_FLATLINE`, `HR_LOW_COVERAGE`, `HR_LONG_GAP`, `HR_SENSOR_SUSPECT`, `POSSIBLE_CADENCE_LOCK`.

## Kadenslåsing

Heuristikk: absolutt forskjell under 3 bpm/spm i minst 60 sekunder. Kadens dobles ikke uten dokumentert enhetsgrunnlag. Hvis median kadens er under 120, er status `INSUFFICIENT_EVIDENCE`.

Naturlig sammenfall mellom puls og kadens er ikke alene sensorfeil. Status er `POSSIBLE`, `PROBABLE` eller `INSUFFICIENT_EVIDENCE`. Dette er ikke en medisinsk vurdering.

## GPS og høyde

GPS-kvalitet vurderer dekning, hopp, avbrudd og distanseavvik hver for seg. Distanseavvik alene er ikke GPS-feil. Original høydeprofil beholdes.

## Kjente begrensninger

- Optisk håndleddspuls og beltepuls kan ikke alltid skilles fra `device_name` alene.
- Bakkekontaktbalanse lagres ikke som eget aktivitetsfelt i dagens skjema.
- Eksplisitt EPOC kan mangle selv om Garmin Training Load finnes.
- Klokketemperatur er ikke dokumentert lufttemperatur.
