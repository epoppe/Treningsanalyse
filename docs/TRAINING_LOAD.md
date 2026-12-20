# Treningsbelastning: kilder, dekning og historikk

`TrainingStressService` leverer samme datogrunnlag til `/training-stress/metrics`,
`/training-stress/summary` og de to Python-metodene for periodeberegning. Begge
grenser er inklusive. `days=30` betyr i dag i konfigurert aktivitetssone og de
29 foregående dagene. Økter tilordnes klokkens lokale dato; historiske rader
uten slik dato tolkes fra UTC med `ACTIVITY_TIMEZONE`.

## Hva som kan summeres

- `epoc` er eksplisitt Garmin EPOC, `garmin_training_load` er Garmins
  `activityTrainingLoad`. Ingen av dem er TSS eller inngår i TSS-estimatet.
- `original_tss` er eksplisitt TSS fra kilden, også når verdien er 0.
- Ellers bruker `tss-intensity-v2` varighet i timer × IF² × 100. Dersom IF
  mangler, kan gjennomsnittspuls delt på øktens terskelpuls gi en grov
  intensitetsfaktor. Det er et estimat, ikke en målt terskel eller en
  rekonstruksjon av pulskurven. Dagens terskel fylles ikke inn bakover.
  Uten grunnlag er resultatet `null`.
- `confidence` er en metodevekt (original 1, IF 0,8, pulsforhold 0,5, mangler 0),
  ikke en kalibrert sannsynlighet. `activity_load_estimates` bevarer hver ny
  revisjon med verdi, type, kilde, metode, enhet, innganger, fingeravtrykk,
  versjon, kvalitet, vekt og beregningstid. Det gjeldende resultatet speiles i
  `training_stress_score` og `metric_provenance`. Lesekall lagrer ingenting.
- Eldre `training_stress_score` kunne være kopiert fra EPOC, og eldre `epoc`
  kunne være en Garmin-belastning eller et estimat. Migreringen flytter de
  uklassifiserte tallene uendret til `legacy_training_stress_score` og
  `legacy_epoc`. Historisk TSS-proveniens beholdes i revisjonstabellen;
  ukjente opplysninger forblir ukjente. Eldre ID-baserte cacheverdier brukes ikke.

## Kalender og utjevning

`coverage_status=activity` betyr at alle dagens observerte økter har TSS.
`rest` krever bekreftet synkdag uten økter og gir 0. `unknown` er en dag
uten økter og uten bekreftet synk. `incomplete` betyr at minst én økt mangler
TSS. De to siste gir `null` og ingen oppdatering av forrige kjente tilstand.
Form vises ikke på slike dager. Lange hull gir derfor ikke dokumentert
restitusjon, og nivået etter et hull må tolkes med varsomhet.

`avg_daily_load` bruker kun dager med kjent belastning, inkludert hvile.
`avg_active_day_load` bruker kun aktive dager med kjent belastning.
`days_with_activity` teller også dager med ufullstendige økter. `missing_days`
teller ukjente og ufullstendige dager. `data_coverage_pct` er andelen av
`total_calendar_days` med kjent belastning. Tre treningsdager à 70 i en
fullstendig uke gir 210 totalt, snitt 30 og 70, og fire hviledager.

Begge varianter bruker `ny = forrige + α × (dagens TSS − forrige)` og
`Form = CTL − ATL` etter dagens oppdatering. Beregningen begynner ved første
økt i tilgjengelig historikk, ikke første dag i diagrammet. Den leser aldri
senere økter inn i en tidligere dags tilstand.

- Standard `smoothing=tau-v1`: nullstart, diskret tidskonstant med `α = 1/42`
  for CTL og `1/7` for ATL (Euler-tilnærming, ikke eksakt kontinuerlig eksponential).
- `smoothing=legacy-span-v1` på begge GET-endepunktene: eldre utjevning med
  første positive dag som start og `α = 2/(span+1)`, altså `2/43` og `2/8`.
  Samme tall for span gir raskere respons enn for tidskonstant. Dette er en
  skrivebeskyttet metodesammenligning på dagens TSS-grunnlag; tidligere
  sammenblanding av enheter eller nullfylling av hull gjenskapes ikke.

## Kvalitet på CTL, ATL og Form

CTL- og ATL-tilstanden fryses fortsatt på dager med `unknown` eller `incomplete`.
Kvalitetsfeltene endrer ikke TSS, CTL, ATL eller Form. De beskriver bare hvor
godt historikken frem til den aktuelle dagen dekker belastningen.

`activity` og `rest` er kjent belastning. `unknown` og `incomplete` er ukjent.
Vinduene er de siste 7 og 42 kalenderdagene, uavhengig av valgt visningsperiode,
og bruker aldri senere dager. Historikken starter ved første dag med aktivitet,
ufullstendig økt eller bekreftet hvile, også når hvilen ligger før første økt
og før valgt visningsperiode. Tidligere ukjente dager telles ikke som hull. Når historikken er kortere enn vinduet, er dekningsandelen basert på de
dagene som finnes.

- ATL: `GOOD` ved 7 av 7 kjente dager, `MODERATE` ved 5–6, ellers `LOW`.
- CTL: `GOOD` ved minst 95 % dekning siste 42 dager, `MODERATE` ved minst 80 %,
  ellers `LOW`. Et sammenhengende hull på minst 7 dager i vinduet senker CTL
  ett nivå.
- Form bruker den laveste kvaliteten av CTL og ATL.
- `INSUFFICIENT_HISTORY` brukes når historikken er kortere enn vinduet, slik at
  oppstart skilles fra hull i etablert historikk.

`limiting_metric` er `ATL`, `CTL`, `BOTH` eller `NONE` og følger `QUALITY_RANK`.
Den svakeste vurderingen forklarer Form. Ved lik kvalitet kan begge relevante
årsaker vises. En metrikk med `GOOD` beskrives ikke som usikker.
`primary_quality_reason` skiller for kort historikk fra manglende dager, og
nevner lange sammenhengende hull når de reduserer CTL. Frontend viser denne
prioriteringen uten egen rangering.

Syvdagersendringene `ctl_change_7d`, `atl_change_7d` og `form_change_7d` er
differansen mot nøyaktig sju kalenderdager før valgt sluttdato. De leses fra
samme beregnede serie som visningen, også når perioden er kortere enn åtte
dager, og bruker ikke senere dager. Manglende verdi gir `null`, ikke 0.
`trend_comparison_available` er sann bare når endringen både kan beregnes og
datagrunnlaget i sammenligningsperioden er godt. Ellers forklarer
`trend_comparison_reason` om verdien mangler eller om grunnlaget er svakt.

Grensene er operative heuristikker, ikke vitenskapelig kalibrerte
sannsynligheter. De kan justeres i `training_stress_service.py`.

`daily_training_load` er gjenoppbyggbare sjekkpunkter, ikke rådata.
Motoren leser relevante skalarer for hele historikken frem til sluttdato,
uten FIT/JSON. Den kontrollerer dato, dekningsstatus og innganger i en kjede av
fingeravtrykk. En sletting, tilbakedatert rettelse eller ny synkdekning endrer
kjeden fra den første berørte dagen. Bare denne delen av serien beregnes og
skrives på nytt, også for allerede lagrede senere dager. Uendret historikk
krever fortsatt en lineær kontroll, men ingen ny utjevning eller skriving.
Mellomverdier lagres med full presisjon; visningsverdiene avrundes til én desimal.

## Kontrollert omberegning

Ta sikkerhetskopi, oppgrader databasen med Alembic og stans samtidige importer.
Kjør lokalt fra `backend/` med eksplisitt intervall; ingen Garmin-tilgang kreves:

```bash
PYTHONPATH=. .venv/bin/python -m scripts.rebuild_training_load --start 2008-01-01 --end 2026-12-20 --dry-run
PYTHONPATH=. .venv/bin/python -m scripts.rebuild_training_load --start 2008-01-01 --end 2026-12-20 --apply --batch-size 200 --max-batches 1
PYTHONPATH=. .venv/bin/python -m scripts.rebuild_training_load --start 2008-01-01 --end 2026-12-20 --apply
```

Uten `--apply` telles mulige endringer uten lagring. Hver batch lagrer
revisjoner og siste behandlede aktivitets-ID i samme transaksjon. Kjør samme
intervall og versjon på nytt for å fortsette. Siste batch oppdaterer også
dagstilstandene. Ved fullført kjøring skanner neste gjennomgang intervallet fra
start og hopper over uendrede resultater. `changes` inkluderer også versjonert
registrering av manglende grunnlag. Testene i `backend/tests/test_training_load.py`
dekker blant annet avbrudd, gjenopptakelse, datohull og periodeuavhengighet.
