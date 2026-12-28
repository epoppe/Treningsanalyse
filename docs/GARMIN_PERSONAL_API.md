# Garmin Personal API

Kartlegging 28. desember 2026. Dagens produksjonsintegrasjon er fortsatt `python-garminconnect` via `GarminAuthManager` og `GarminClient`. Personal API er en valgfri, avgrenset adapter. Ingen datatype er live-verifisert mot en Personal API-nøkkel i denne leveransen.

Kilder som ble lest:

- https://developer.garmin.com/gc-developer-program/personal/personal-api/
- https://developer.garmin.com/gc-developer-program/personal/personal-faq/
- https://developer.garmin.com/gc-developer-program/personal/swagger-docs/ (OpenAPI 1.0.0, hentet fra den offisielle swagger-siden samme dag)

Swagger lister 28 GET-stier. Token-endepunktet står på Personal API-siden, ikke i swagger. Svarkroppen for token er ikke beskrevet på de tre sidene. Garmin sin offisielle klient `garmin/connect-personal-api-python` leser svaret som et JWT i klartekst og bruker `exp`. Adapteren følger den formen og avviser andre former.

## Lokal konfigurasjon

1. Logg inn på Garmin Connect og opprett en Personal API-nøkkel. Nøkkelen vises bare én gang.
2. Legg nøkkelen i `backend/.env` som `GARMIN_PERSONAL_API_KEY`, eller lagre den i en fil og sett `GARMIN_PERSONAL_API_KEY_FILE`.
3. Ikke lim nøkkelen inn i chat, logger eller frontend.
4. Token caches i `TOKEN_DIR/garmin_personal_token.json` med filmodus 0600. Filen er adskilt fra `garmin_tokens.json`.
5. Uten nøkkel starter appen som før. Sammenligning returnerer `not_configured`.

Nøkkelen kan settes til å utløpe etter 30, 90, 180 dager eller ett år. Access token varer 24 timer eller til nøkkelen utløper. Refresh-token finnes ikke. Avvist nøkkel gir én feil, ikke gjentatte innloggingsforsøk.

## Statusord

| Ord | Betydning |
| --- | --- |
| Dokumentert | Står i gjeldende swagger eller på de offisielle sidene |
| Implementert | Finnes i denne adapteren |
| Fixture-testet | Dekket av syntetiske svar |
| Live-verifisert | Bekreftet med brukerens Personal API-nøkkel |
| Ikke tilgjengelig | Ikke i swagger |
| Ukjent | Endepunkt finnes, men felt, enhet eller historikk er ikke bekreftet |

Ingen rad er live-verifisert.

## Kompatibilitetsmatrise

Dagens kilde er garminconnect med mindre annet står. Tidsoppløsning og historikk under Personal API er bare det swagger sier.

| Datatype | Dagens kilde | Personal API | Felt og enhet | Oppløsning | Historikk | Datosemantikk | Verifisert | Konsekvens |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Aktivitetsliste | `activitylist-service` via garminconnect | Dokumentert: `GET /activitylist-service/activities/search/activities` | SummarizedActivityDTO. Distanse m, varighet s, puls bpm | Per aktivitet, paginert med `start`/`limit` | Ikke dokumentert | `startDate`/`endDate` er lokal startdato. `startTimeGMT` mangler offset | Fixture | Behold garminconnect |
| Aktivitetssammendrag | activitylist + `activity/{id}` | Dokumentert: `GET /activity-service/activity/{activityId}` | ActivitySummaryDTO med summaryDTO | Per aktivitet | Ikke dokumentert | Lokal og GMT uten offset | Fixture | Samme feltnavn er ikke nok til bytte |
| FIT-fil | `download-service/files/activity/{id}` | Dokumentert, svar er zip | Originalformat | Per aktivitet | Ikke dokumentert | Ingen | Fixture av zip-signatur | Behold garminconnect til zip/FIT er live-sjekket |
| Aerob TE | activitylist `aerobicTrainingEffect`, detalj ofte `trainingEffect` | Dokumentert på begge skjema | Tall, skala ikke spesifisert utover dagens 0–5-bruk | Per aktivitet | Ikke dokumentert | Aktivitetsdato | Fixture | Sammenlign felt for felt. Ikke bytt |
| Anaerob TE | `anaerobicTrainingEffect` | Dokumentert | Tall | Per aktivitet | Ikke dokumentert | Aktivitetsdato | Fixture | Behold garminconnect |
| Garmin Training Load | `activityTrainingLoad` | Dokumentert som `activityTrainingLoad` | Enhet ikke dokumentert i swagger | Per aktivitet | Ikke dokumentert | Aktivitetsdato | Fixture | Eget felt. Ikke EPOC |
| Eksplisitt EPOC | Bare `epoc`/`EPOC` | Ikke i swagger. Treff på «epoch» er tidsstempler | — | — | — | — | Ikke tilgjengelig | Ikke fyll EPOC fra Training Load |
| Døgnpuls | `dailyHeartRate/{bruker}` | Dokumentert: `GET /wellness-service/wellness/dailyHeartRate?date=` | `heartRateValues` med deskriptorer. Puls bpm | Intradag, frekvens ikke dokumentert | Én dato per kall | `calendarDate` kan være ConnectDate | Fixture | Sammenlign antall og null/0 før bytte |
| Hvilepuls | samme dailyHeartRate | Dokumentert `restingHeartRate` | bpm i dagens lagring; swagger sier integer | Dag | Én dato | Kalenderdato | Fixture | Behold garminconnect |
| Nattlig HRV | `/hrv-service/hrv/{dato}` | Dokumentert samme sti, pluss døgnoversikt | `lastNightAvg`, `hrvReadings`. Enhet ikke skrevet på feltet | Natt + målinger | Range uten dokumentert maks | `calendarDate` YYYY-MM-DD. Tidsstempel uten Z | Fixture | Behold garminconnect |
| Søvnaggregat | usersummary / dailySleepData | Dokumentert `dailySleep` og summaries, maks 31 dager | `sleepTimeSeconds` ekskluderer lurer | Natt | Summaries maks 31 dager | `calendarDate` | Fixture | Aggregat kan sammenlignes. Ikke bytt uten live-sjekk |
| Søvnforløp | `sleepLevels` fra dailySleepData | Ikke i DailySleepDTO | — | — | — | — | Ikke tilgjengelig i skjema | Nattvisningen må fortsatt bruke lokal garminconnect-serie |
| Stress | `dailyStress` intradag + aggregat | Dokumentert dagsstress, maks 28 dager | Dagsverdier 0–100. Ingen `stressValuesArray` | Dag | Maks 28 dager per kall | Kalenderdato | Fixture | Intradag mangler. Behold garminconnect |
| Body Battery | daily report med serie | Dokumentert, maks 31 dager, `bodyBatteryValuesArray` | 0–100 | Dag + rå serie | Maks 31 dager | `date` | Fixture | Mulig senere sammenligning. Ikke bytt nå |
| Skritt | usersummary + chart | Dokumentert dagssteg, maks 28 dager. Ingen intradag-chart i swagger | `totalSteps` | Dag | Maks 28 dager | Kalenderdato | Fixture | Døgnkurve for skritt kan ikke erstattes |
| Intensitetsminutter | usersummary / daily IM | Dokumentert på usersummary og v2 | moderate/vigorous minutter | Dag | v2 opptil 1 år | Kalenderdato | Fixture | Behold garminconnect |
| Respirasjon | `daily/respiration` serie | Bare dagsaggregat i usersummary. Ingen serie-sti | breaths/min på v2 | Dag | Ikke egen serie | Kalenderdato | Ikke tilgjengelig som serie | Behold garminconnect |
| SpO₂ | `daily/spo2` | Dokumentert `spo2acclimation/{dato}` med serie | prosent | Dag + serie | Én dato | Tidsstempel uten Z | Fixture | Sammenlign før bytte |
| VO₂maks | `maxmet/latest/{dato}` | Dokumentert `maxmet/daily/{start}/{end}` | `vo2MaxValue`, `vo2MaxPreciseValue` | Dag | Ikke dokumentert maks | `calendarDate` | Fixture | Annen sti enn dagens latest. Ikke bytt |
| Treningsstatus | `trainingstatus/daily` | Ikke i swagger | — | — | — | — | Ikke tilgjengelig | Behold garminconnect |
| Belastningsbalanse | `trainingloadbalance/latest` | Ikke i swagger | — | — | — | — | Ikke tilgjengelig | Behold garminconnect |
| Endurance Score | `endurancescore` | Ikke i swagger | — | — | — | — | Ikke tilgjengelig | Behold garminconnect |
| Hill Score | `hillscore` | Ikke i swagger | — | — | — | — | Ikke tilgjengelig | Behold garminconnect |
| Restitusjonstid | `recoveryTime` på aktivitetsdetalj | Ikke i swagger | — | — | — | — | Ikke tilgjengelig | Behold garminconnect |
| Terskel | aktivitet + lactate threshold-kall | `lactateThresholdHeartRate` og `lactateThresholdSpeed` på aktivitet. Eget terskelendepunkt mangler | bpm og m/s på summary | Per aktivitet | Ikke dokumentert | Aktivitet | Fixture av skjema | Ikke erstatt dagens terskelhistorikk |
| Pulssoner | Ikke hentet i dag | Dokumentert `heartRateZones/v2` | Soner per sport. Floor er nedre pulsgrense. Enhet ikke skrevet | Gjeldende konfig | Ikke historikk | Ingen øktdato | Fixture | Vis ved siden av appens terskelpuls. `generateDefaults=false`. Ikke skriv om gamle økter |
| Vekt | Weight-tabell finnes, ingen aktiv henting | Dokumentert `weight/all`, maks 364 dager | `weight` i kg. Kroppssammensetning uten enhet | Per måling | Maks 364 dager | `calendarDate` lokal, `timestampGMT` epoch ms | Fixture | Egen tabell. Påvirker ikke segmentvekt |
| Workout | Ikke hentet | Dokumentert `activity/{id}/workouts` | Steg med mål og sluttvilkår. Navnefeltet beskrives som utført økt. Tom liste når ingen økt | Per aktivitet | Ikke dokumentert | `timeCreated` uten offset | Fixture | Vis stegene adskilt fra FIT-runder. Ikke kall dem bekreftet plan før live-sjekk |
| Søvnbehov og lurer | Ikke lagret | Dokumentert på DailySleepDTO | `napTimeSeconds`, `dailyNapDTOS`, `sleepNeed`. Søvnbehov uten enhet | Natt | Per dato | `calendarDate` | Fixture | Egen lokal visning. Ikke dobbelttell |
| Væske | Ikke i dagens helseflyt | Dokumentert hydration, maks 31 dager | ml | Dag | Maks 31 dager | Kalenderdato | Ikke live | Utsett |
| Kosthold | Ikke i dagens flyt | Dokumentert food logs per dato | Næring | Dag | Én dato | `mealDate` | Ikke live | Utsett. Fravær gir ikke kvalitetsvarsel |

## Provider per datatype

Alle eksisterende produksjonsdatatyper blir på garminconnect. Personal API kan velges i konfigurasjon, men effektiv skriver forblir garminconnect. Avviket vises i `/api/garmin/personal/status`. Det finnes ingen automatisk fallback.

Konteksttypene pulssoner, vekt, workout og søvnekstra skrives bare av eksplisitt import til egne tabeller.

## Nye datatyper

| Kandidat | Nytte | Tilgjengelighet | Kostnad | Tolkning | Beslutning |
| --- | --- | --- | --- | --- | --- |
| Pulssoner | Viser Garmins gjeldende soner ved siden av appens LT-soner | Dokumentert, ikke live | Lav | Ikke historisk fasit. Enhet udokumentert | Implementert som lokal kontekst |
| Vekt | Kontekst for belastning | Dokumentert kg. Sammensetning uten enhet | Lav | Flere målinger samme dag beholdes | Implementert i egen tabell |
| Workout | Steg med mål, adskilt fra runder | Dokumentert, kan være tom | Middels | Swagger sier både utført økt og steg med mål. Live må avgjøre om det er planen | Implementert visning fra lokal lagring |
| Søvnbehov og lurer | Supplerer nattvisningen | Dokumentert. Søvnforløp mangler | Lav | Lurer er ikke nattesøvn. Enhet for behov ukjent | Implementert uten å endre `sleep` |
| Væske og kosthold | Lav uten registreringer | Dokumentert | Høy hvis full logg | Tom logg er ikke datamangel | Utsett |

## Sammenligning og import

`POST /api/garmin/personal/compare` henter et lite utvalg og sammenligner med lokale rader. Kallet skriver ikke databasen og publiserer ikke coaching.

`POST /api/garmin/personal/import-context` kan lagre kontekst for inntil 7 dager og 5 aktiviteter. Jobben kan stoppes og gjenopptas. Den oppdaterer ikke `data_version`.

Vanlig frontend-lesing bruker bare lokale GET-endepunkter.

## Tilbakeføring

1. Fjern `GARMIN_PERSONAL_API_KEY` og nøkkelfil.
2. Slett `garmin_personal_token.json`.
3. La garminconnect-synk være urørt.
4. Ved behov kan kontekstrader ligge urørt. De inngår ikke i analyser. Nedgradering av migrasjon `a8f3c1e70b24` fjerner bare de nye tabellene.

## Gjenstår å verifisere live

- Token-svar og faktisk feltdekning på kontoen
- Om dailySleep likevel inneholder søvnforløp utover skjemaet
- Om FIT-nedlasting gir zip med FIT
- Om `trainingEffect` og `aerobicTrainingEffect` matcher lagrede verdier
- Historisk rekkevidde
- Rate limit og Retry-After i praksis
- Om vekt og pulssoner faktisk finnes for kontoen
- Om `generateDefaults=false` returnerer tom liste når brukeren mangler egne soner
- Om workout-steg er den planlagte økten eller en kopi av gjennomføringen
- Enhet for søvnbehov og kroppssammensetning
