# Historisk validering

`backend/scripts/validate_training_history.py` leser den konfigurerte lokale databasen. Ved SQLite åpnes filen med `mode=ro` og `PRAGMA query_only=ON`.

Standardkjøring:

```bash
cd backend
PYTHONPATH=. .venv/Scripts/python.exe scripts/validate_training_history.py --summary
```

Full gjennomgang:

```bash
PYTHONPATH=. .venv/Scripts/python.exe scripts/validate_training_history.py --full --include-record-audit --format markdown
```

Verktøyet gjør ingen Garmin-kall, ingen modelltrening, ingen etterfylling og ingen endring av rekorder eller manuelle beslutninger.

Filtre: `--year`, `--date-from`, `--date-to` og `--activity-type`. Enkeltaktiviteter som feiler stopper ikke resten av rapporten. Personlige resultater skal hentes fra den faktiske lokale databasen. De skal ikke hardkodes.

## Tolkning

- Dekning viser andelen relevante observasjoner som har data.
- Gyldighet viser andelen tilgjengelige observasjoner som består kontrollene.
- `SOURCE_NOT_EXPOSED` er en kildebegrensning, ikke 0 prosent dekning.
- Analysegrunnlag skiller datatilgang, teknisk beregning, modellvalidering og underbygget konklusjon.
