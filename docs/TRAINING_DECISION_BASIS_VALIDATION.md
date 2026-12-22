# Skrivebeskyttet verifisering av beslutningsgrunnlaget

`backend/scripts/validate_training_decision_basis.py` leser en eksisterende treningsdatabase og rapporterer hva som faktisk begrenser de personlige analysene.

Skriptet gjenbruker TSS-dekning, lagrede løpssegmenter, klassifisering, `training_response_evidence` og `recovery_analysis_coverage`. Det bygger ingen ny treningsanalyse og gir ingen anbefaling.

## Skrivebeskyttelse

Databasen må finnes fra før. Tilkoblingen bruker SQLite URI `mode=ro` og `PRAGMA query_only=ON`. WAL leses sammen med hovedfilen. Skriptet kopierer ikke bare `.db`-filen.

Det starter ikke appen, kjører ikke Alembic, oppdaterer ikke data og kaller ikke Garmin.

Dataopprinnelse er `UNKNOWN` med mindre operatøren setter `--data-origin SYNTHETIC` eller `--data-origin DEVELOPMENT`, eller bekrefter brukerdata med `--confirm-user-data`. Eierskap utledes ikke fra filnavn eller mappe.

Valgt databasesti vises lokalt i terminalen. Rapportfilen inneholder ikke full sti, råaktiviteter eller innloggingsdata.

## Evidensport

Hvert område får én av:

- `SOURCE_NOT_VERIFIED`
- `TECHNICAL_ERROR`
- `INCOMPATIBLE_EVIDENCE`
- `DATA_COVERAGE_INSUFFICIENT`
- `NO_REPEATED_POSITIVE_HISTORY`
- `READY_FOR_HISTORICAL_REVIEW`

`READY_FOR_HISTORICAL_REVIEW` krever bekreftet brukerdata, sporbar og kompatibel proveniens og minst én kvalifisert gruppe. Statusen betyr bare at området kan vurderes som historisk evidens.

## Lokal kjøring på Windows

Fra repoet, med backend-venv:

```powershell
$data = if ($env:TRAININGSANALYSE_DATA_DIR) { Join-Path $env:TRAININGSANALYSE_DATA_DIR "data" } else { Join-Path $env:LOCALAPPDATA "Treningsanalyse\data" }
backend\.venv\Scripts\python.exe backend\scripts\validate_training_decision_basis.py --database (Join-Path $data "treningsanalyse.db") --data-dir $data --confirm-user-data --output-json (Join-Path $env:TEMP "training-decision-basis.json")
```

Utviklingsdatabasen i repoet er ikke den personlige databasen.

Personlig validering krever den lokale databasen. Del bare aggregerte felt videre: dataopprinnelse, periode, TSS-dagsstatuser, komplette belastningsblokker, dekningsintervaller, lengste udekkede periode, segmenttellinger, klassifiseringstellinger, evidens- og restitusjonsstatus per område, eksklusjonsårsaker, tekniske tiltak, kjøretid og antall databaseoppslag. Ikke del full sti, råaktiviteter eller innloggingsdata.

`READY_FOR_HISTORICAL_REVIEW` er ikke en treningsanbefaling.
