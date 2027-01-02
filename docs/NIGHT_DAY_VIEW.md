# Natt- og døgnvisning

Visningen ligger under Analyse → Restitusjon som `?visning=natt` og `?visning=dogn`. Den leser bare lokale data. Sideåpning kaller ikke Garmin og starter ikke etterfylling.

## Dato og tid

- Nattens visningsdato er oppvåkningsdatoen. I den lokale databasen er `sleep_timeline.calendar_date`, `sleep_stages.sleep_date` og `hrv_night.calendar_date` denne datoen. Søvnforløpet krysser midnatt, så lesingen henter også kalenderpartisjonene før og etter.
- Hvis søvnraden ligger på en nabodato, velges den raden der siste lokale tidspunkt faller på oppvåkningsdatoen.
- Døgnets visningsdato er lokal kalenderdato. Start og slutt er lokal midnatt til neste lokale midnatt, så et døgn ved sommertidsskifte er 23 eller 25 timer.
- Lagrede tidsseriepunkter er epoch-millisekunder i UTC. Naive databasetidspunkt tolkes som UTC.
- Klokkeslett vises i valgt tidssone. Tidssone fra registreringen finnes ikke på disse seriene. Uten `sone` i URL brukes `ACTIVITY_TIMEZONE` (standard `Europe/Oslo`) og visningen merker antakelsen.
- Mangler søvnforløpet, vises natten som lokalt kalenderdøgn og begrensningen står i visningen.

## API

`GET /api/health/timeline?mode=night|day&date=YYYY-MM-DD&timezone=Europe/Oslo&tracks=sleep_stages,heart_rate`

- `tracks` kan utelates. Da brukes standardspor.
- Natt, standard: `sleep_stages`, `heart_rate`, `hrv`. Valgfritt: `respiration`, `spo2`.
- Døgn, standard: `heart_rate`, `stress`, `body_battery`, `activities`. Valgfritt: `steps`, `respiration`, `spo2`, `sleep_stages`.
- Hvert spor har kilde, enhet, status, antall gyldige målinger, oppløsning og om kurven er nedskalert.
- Oppsummeringen beregnes fra alle gyldige målinger i tidsrommet, ikke fra den nedskalerte skjermserien.
- Negative kildekoder returneres som `status_points` og tegnes ikke som 0.
- Gyldig 0 beholdes. Manglende aggregat returneres som `null`.
- Body Battery intradag lagres ikke. Sporet har status `not_stored`. Daglige verdier for opplading og tapping returneres når de finnes.
- Ugyldig modus, dato, tidssone eller spor gir 422.

Statusverdier: `available`, `partial`, `not_synced`, `garmin_reported_none`, `rejected_quality`, `reported_empty`, `not_stored`, `read_error`.

## Lokalt datagrunnlag i utviklingsmiljøet

Bekreftet i `backend/data/treningsanalyse.db` 28. desember 2026:

| Datatype | Lagring | Dekning |
| --- | --- | --- |
| Søvnforløp | `garmin_health_timeseries.sleep_timeline` og `sleep_stages` | 2026-11-29 til 2026-12-05, 123 stadier |
| Puls | `heart_rate_day` | 2026-11-29 til 2026-12-05. 2026-12-03 er delvis |
| HRV natt | `hrv_night` | 2026-11-29 til 2026-12-05. Ikke RR-intervaller |
| Respirasjon | `respiration_day` | Samme netter, ikke hele kalenderdøgnet |
| SpO₂ | `spo2_day` | Samme netter, ikke hele kalenderdøgnet |
| Skrittintervaller | `steps_interval` | 2026-11-29 til 2026-12-04. Gyldig 0 finnes |
| Stress | `stress.detailed_stress_data` | 2026-11-29 til 2026-12-04. Kodene -1 og -2 finnes |
| Søvnaggregat | `sleep` | 0 rader. Søvntid, score og Garmins oppvåkninger mangler |
| HRV-aggregat | `hrv` | 0 rader |
| Body Battery | `body_battery` | 0 rader. Intradagskurve er ikke lagret |
| Aktiviteter | `activities` | 0 rader |

Implementasjonen kan lese aggregatene når de finnes. Tom tabell er ikke bevis på at klokken mangler støtte.

For natten 2026-11-29 starter søvnforløpet 21:57 lokal tid, mens første lagrede puls er 00:00 fordi forrige pulsdøgn ikke ligger i databasen. Pulssporet blir derfor delvis.

## Etterfylling

Natt- og døgnvisningen viser datagrunnlaget for valgt dato per spor. Punktantall er lagrede målinger, ikke tidsdekning. Puls for en natt er delvis når forrige kalenderdøgn mangler. Valgfrie spor som respirasjon og SpO₂ blokkerer ikke de påkrevde sporene. Etterfylling starter fra panelet med forhåndsvisning for den valgte datoen, eller via lenken til `/data/kvalitet` med `start_date` og `end_date` for partisjonene som overlapper valgt natt eller døgn. Etter ferdig jobb oppdateres natt- og døgnspørringene. Tilgjengelige spor blir stående mens jobben pågår, og sluttteksten sier hva som fortsatt mangler.

## Kjente begrensninger

- Ingen registrert tidssone per måling.
- Body Battery kan ikke vises som kurve før intradagsserien lagres. Det krever ikke ny visning, men lagringen finnes ikke i dag.
- Respirasjon og SpO₂ i den lokale databasen dekker natt, ikke nødvendigvis hele døgnet.
- Søvnstadier er klokkeestimater. Avledet antall våkenperioder er sammenslåtte AWAKE-intervaller, ikke Garmins lagrede oppvåkningstall.
- Aktivitetsmarkører vises bare når aktiviteter er lagret lokalt.

## Ytelse

Målt 28. desember 2026 på denne Linux-maskinen (4 CPU) mot `backend/data/treningsanalyse.db`. Databasen har 7 pulsdøgn, 7 netter og 6 stressdøgn. Dette er ikke brukerens produksjonsdatabase.

- Lokal `GET /api/health/timeline`, 30 repetisjoner etter én oppvarming: natt over midnatt p95 12,5 ms, døgn p95 13,1 ms, døgn med valgfrie spor p95 18,6 ms.
- Produksjonsbygg på `next start`: første synlige nattinnhold 431 ms ved kald lasting, og 362–477 ms ved fem nye åpninger av samme adresse.

## Manuell kontroll

1. Åpne `/analyse/restitusjon?visning=natt&date=2026-11-30` og kontroller at tidsrommet starter kvelden før.
2. Bytt til døgn og kontroller separate spor for puls og stress.
3. Åpne valgfritt spor og se at det først da hentes.
4. Bruk tilbake, frem og oppfriskning.
5. Åpne etterfyllingslenken og kontroller at perioden er forhåndsutfylt.
6. Klikk en dato i søvn-, HRV-, stress- eller Body Battery-grafen.
