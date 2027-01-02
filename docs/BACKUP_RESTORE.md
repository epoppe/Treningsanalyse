# Backup, verifikasjon og gjenoppretting

En opprettet backupfil er ikke bevis på at appen kan gjenopprettes. Status skiller mellom backup opprettet, filintegritet kontrollert og gjenoppretting testet.

## Hva som tas med

| Klasse | Innhold | Backup |
| --- | --- | --- |
| Uerstattelig | Manuelle vurderinger, planer, anbefalingshistorikk | Ja, i databasen |
| Kildedata | Aktiviteter, helse, FIT/Parquet | Ja |
| Konfigurasjon | Ikke-hemmelig offentlig konfigurasjon | Ja, `config_public.json` |
| Gjenoppbyggbart | Cache og avledede mellomlagre | Nei |
| Midlertidig | Logger, midlertidige filer | Nei |
| Hemmeligheter | Passord, API-nøkler, tokens, `.env` | Nei |

Etter gjenoppretting må Garmin-innlogging, tokenfiler og eventuelle API-nøkler settes opp på nytt.

## Konsistens

Databasen kopieres med SQLite sitt backup-API mens WAL er aktiv. Deretter kopieres nødvendige kildefiler. Backupen skrives først til en midlertidig mappe og publiseres først når manifest og SHA-256 er kontrollert. En avbrutt backup vises ikke som vellykket, og forrige gyldige backup overskrives ikke.

Manifestet inneholder backup-ID, tidspunkt, commit når den finnes, Alembic-revisjon, filer, størrelser, SHA-256, utelatelser, formatversjon og verifikasjonsstatus.

## Automatikk og retensjon

Når appen kjører, tas backup høyst én gang i døgnet hvis data er endret. Uteblitt backup hentes inn ved neste oppstart. Skjemaendring tar backup først. Backup av en annen database enn den konfigurerte produksjonsdatabasen legges ved den databasen, slik at tester og migreringer ikke blir siste produksjonsbackup. «Ta backup nå» finnes under Data og innstillinger.

Standard retensjon er 7 app-opprettede backuper. Siste verifiserte backup slettes ikke. Ukjente filer i backupmappen slettes ikke.

Backup på samme disk beskytter ikke mot diskhavari. Et annet mål kan settes med `BACKUP_DIR`.

## Gjenoppretting

«Kontroller gjenoppretting» leser manifestet, kontrollerer filene og gjenoppretter til en separat midlertidig datarot. Kontrollen kjører SQLite-integritet, skjemasjekk og leser aktiviteter, helse, planer og manuell historikk. Den skriver ikke til produksjonsdatabasen, kontakter ikke Garmin og sender ikke varsler.

«Forhåndsvis gjenoppretting» viser valgt backup, tidspunkt, skjema, hva som erstattes og om nyere data kan gå tapt. Faktisk restore krever forhåndsvisning og eksplisitt bekreftelse. Før utskifting tas en sikkerhetsbackup. Hvis aktivering feiler, tilbakeføres forrige tilstand. Restore over aktive brukerdata skal ikke kjøres som en del av vanlig kontroll.

Retensjon styres med `APP_BACKUP_KEEP` og er 7 som standard. Før kopiering sjekkes ledig plass mot estimert behov.
