# Datagrunnlag for restitusjonsanalyser

`GET /api/analysis/personal/recovery-analysis-coverage` gir én skrivebeskyttet oversikt over hvor godt det lagrede datagrunnlaget støtter fem eksisterende analyser. Oversikten beregner ikke nye korrelasjoner og endrer ikke metodekravene.

## Analyser

| Identifikator | Kilde | Periode |
| --- | --- | --- |
| `SLEEP_DURATION` | `sleep_speed_response` | 12 måneder |
| `CUMULATIVE_SLEEP_DEVIATION` | `cumulative_sleep_response` inne i søvnresponsen | 12 måneder |
| `NIGHTLY_HRV` | `hrv_speed_response` | 12 måneder |
| `RESTING_HR_DEVIATION` | `resting_hr_speed_response` | 12 måneder |
| `QUALITY_SESSION_SPACING` | `quality_session_spacing_response` | 36 måneder |

Alle analysene bruker samme referansedato og målpuls, normalt 150 slag. Hver rad viser sin faktiske fra- og til-dato. Periodene skal ikke leses som direkte sammenlignbare.

Samlet søvnavvik hentes fra `cumulative_sleep_response` i søvnresponsen. Søvnanalysen kjøres én gang per forespørsel.

## Dekning

Det beregnes ingen felles dekningsprosent. Hver dekning returneres med teller, nevner, nevnerenhet og prosent når nevneren er dokumentert.

- Søvnvarighet: `sleep_coverage_pct` er gyldige observasjoner delt på kvalifiserte løpeturer. Kildedekningen i oversikten er løpeturer med koblet søvn delt på samme nevner.
- Samlet søvnavvik: `three_night_coverage_pct` og `analysis_coverage_pct` bruker kvalifiserte løpeturer som nevner.
- HRV: `hrv_coverage_pct` bruker kvalifiserte løpeturer. `baseline_coverage_pct` bruker valgte netter etter regelen om én løpetur per natt. `selected_night_count` er den nevneren.
- Hvilepuls: `resting_hr_coverage_pct` bruker kvalifiserte løpeturer. `analysis_coverage_pct` bruker kvalifiserte løpedager.
- Kvalitetsøkter: `pair_coverage_pct` er gyldige øktpar delt på `candidate_pair_count`, ikke på alle kvalitetsøkter.

Null nevner gir `null` prosent, ikke 0 %. 0 gyldige observasjoner av et positivt antall gir 0 %.

## Status

Korrelasjonsstatus normaliseres til `VALID`, `INSUFFICIENT_DATA`, `UNAVAILABLE` eller `ERROR`.

`VALID` betyr bare at den eksisterende metodens minimumskrav er oppfylt. En korrelasjon på 0,0 er et gyldig resultat. Kvalitetsadvarsler om puls, temperatur eller tid beholdes også når korrelasjonen er gyldig.

Hvis én underanalyse feiler teknisk, får den raden `ERROR` og oversikten `PARTIAL` når andre rader kan vises. Intern feilmelding og stacktrace returneres ikke. Manglende data klassifiseres ikke som beregningsfeil.

## Flaskehalser

Eksklusjonsårsaker vises per analyse og merkes med trinn: løpssegmenter ved målpuls, kildedata, tidskobling, referansehistorikk eller metode. Årsakene summeres ikke, fordi noen tellinger overlapper. For eksempel kan `DATE_ONLY_SLEEP_MATCH` også telles som `UNCERTAIN_TIME_MATCH`.

Tom database tolkes ikke som synkroniseringsfeil eller manglende trening.

## Ytelse

Segmentobservasjoner lastes én gang per unik periode: 12 måneder for søvn, HRV og hvilepuls, og 36 måneder for tid mellom kvalitetsøkter. Observasjoner deles ikke på tvers av ulike perioder. Det gjøres ingen databaseoppslag per aktivitet, ingen FIT-innlasting når reservekilden er av, ingen Garmin-kall og ingen ny global cache.

Klassifiseringsgrunnlaget følger valgte `use_manual_session_reviews` og `use_fit_interval_fallback`. FIT-reservekilden slås ikke på automatisk.

## Visning

Fanen Personlig har seksjonen «Datagrunnlag for restitusjonsanalyser». Den hentes først etter knappen «Kontroller datagrunnlaget». De eksisterende enkeltanalysene og aktiveringsknappene er uendret.
