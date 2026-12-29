# Oppgave 7: integrasjonskontroll etter oppgave 1–6

Kontrollen er kjørt 28. desember 2026 mot `main` etter oppgave 1–6. Den legger ikke til nye analysefunksjoner. Lokale rettelser ligger ucommittet i arbeidskopien og er ikke publisert.

## 1. Commit og testmiljø

| Punkt | Observert |
| --- | --- |
| Gjennomgått commit | `af0d375` på `cursor/oppgave-7-integrasjon`, lik `origin/main` |
| Oppgave 1–6 på `main` | `#170` `fcddd6e`, `#171` `bfc17ce`, `#172` `a3e6194`, `#174` `08c32b4`, `#175`/`#173`, `#176` `bb36643`, `#178` `af0d375` |
| Maskin | Windows, lokal utvikling |
| Backend | FastAPI på `127.0.0.1:8000`, `SKIP_GARMIN_INIT=true`, `REDIS_ENABLED=false`, `DATA_REPAIR_MAINTENANCE_ENABLED=false` |
| Frontend | Produksjonsbygg, `npx next start -p 3001` |
| Testdatabase | Isolert kopi i arbeidskopien. Skjema `b3c8e1a70d42`. 2289 aktiviteter |
| Brukerens database | `Treningsanalyse/backend/data/treningsanalyse.db`. Skjema `c7d1e4a82b90` under selve kontrollen. Ikke brukt til feil- eller reparasjonstester |
| Garmin under kontrollen | Ingen e-post i den isolerte prosessen. Vanlig navigasjon gjorde ingen Garmin-kall |
| Personal API under kontrollen | Ikke konfigurert i den isolerte prosessen |

Ytelsestallene gjelder denne maskinen, den isolerte kopien og produksjonsbygget. De skal ikke sammenlignes med andre maskiner, andre datamengder eller utviklingsbygg.

## 2. Status for oppgave 1–6

Statusene under er kontrollresultat, ikke bare dokumentasjon.

| Oppgave | Status | Grunnlag |
| --- | --- | --- |
| 1. Rask sidevisning, snapshots og bakgrunnsjobber | Implementert og verifisert for lokal lesing etter rettelsene. Feil- og omstartsscenarier er delvis verifisert | Lagrede resultater ble lest etter omstart. Vanlige lesekall lå under 500 ms etter indeksen. Kø, krasj, timeout og publiseringsfeil er i hovedsak dekket av eksisterende tester, ikke av live feilinjeksjon i denne kontrollen |
| 2. Navigasjon og organisering av analyser | Implementert og verifisert for kanoniske ruter, periode i URL og gamle bokmerker som ble åpnet | `/training-stress` gikk til `/analyse/belastning`. Form, Belastning, Restitusjon og Sammenhenger ble åpnet. Sammenhenger beholdt egendefinerte datoer i URL, mens API-kallet brukte `period=28d` samtidig som URL fortsatt hadde `period=90d` |
| 3. Natt- og døgnvisning | Implementert og verifisert for åpning, dato, spor og aktivitetskobling. Tooltips er ikke tilstrekkelig verifisert | Natt brukte oppvåkningsdato og krysset midnatt. Døgn brukte lokal midnatt og koblet aktivitet. Første døgnlesing var omtrent 12 s før spørringen ble avgrenset |
| 4. Kontekstuell datakvalitet og reparasjon | Implementert og kjørt mot brukerens database etter kontrollen. Kildebegrensninger gjenstår | Forhåndsvisning var skrivebeskyttet. Automatisk reparasjon ble deretter kjørt live. Helsedetaljer før august 2026 og eldre Training Effect/Training Load fantes ikke i Garmin-svarene |
| 5. Datatilgang og modulgrenser | Implementert og verifisert for de leste stiene | Vanlige GET-kall leste lokale data. Detaljer ble ikke hentet før Graf-fanen. Ingen ny arkitektur ble innført |
| 6. Garmin Personal API | Delvis implementert. Ikke live-verifisert i denne kontrollen | `docs/GARMIN_PERSONAL_API.md` sier fortsatt at ingen datatype er live-verifisert. Manglende nøkkel blokkerte ikke eksisterende garminconnect-lesing. Sammenligning var deaktivert uten nøkkel |

Manglende hovedoppgaver er ikke implementert som del av denne sluttkontrollen.

## 3. Statusoversikt

| Funksjon eller krav | Implementasjon og filer | Test | Faktisk kontroll | Gjenstående begrensning |
| --- | --- | --- | --- | --- |
| Lagret I dag-resultat etter omstart | `dashboard_snapshot_service.py`, today-API | `test_dashboard_fast_path.py`, `test_page_read_performance.py` | Implementert og verifisert. READY-treff, anbefaling og siste aktivitet var til stede | Kontrollert coaching-oppdatering i I dag-grensesnittet ble ikke kjørt ende-til-ende |
| I dag og Plan viser samme uke | `plan/page.tsx`, `page.tsx`, `WeeklyPlanStrip.tsx`, `training_plan_store.py` | `WeeklyPlanStrip.test.tsx`, `test_followup_publish_queue.py` | Implementert og verifisert for gjeldende uke i produksjonsbygget. Åpning av Plan opprettet ikke ny plan | Plan- og I dag-sidene har ingen datovelger. Tidligere og fremtidig dato er kontrollert via API |
| Plan som starter midt i uken | `sessions_in_plan_window`, `plan_vs_actual_service.py` | `test_midweek_plan_keeps_only_days_through_sunday` | Implementert og verifisert via API. Økter og plan mot gjennomført stoppet søndag i startuken | Synlig plan for historisk dato er ikke klikket i grensesnittet |
| STALE plan beholder ikke utløpt uke | `dashboard_snapshot_service.py` | `test_dashboard_fast_path.py` | Implementert og verifisert i test og etter omstart | Today-API kan fortsatt returnere coaching-økter i `weekly_plan`. I dag-siden bruker `/today/week` |
| Aktivitetsliste, detalj, sammenligning, avspilling | aktivitetsruter, `ComparableSessionsCard.tsx`, `replayInterpolation.ts` | aktivitetstester, `replayEngine.test.ts` | Implementert og verifisert for samme aktivitets-ID. Detaljer ble hentet først på Graf-fanen | Avspillingens tidslinje kan avvike ett sekund fra avrundet varighet |
| Tempo uten `:60` | `ActivityCard.tsx`, `cockpitUtils.ts`, `ActivityAnalytics.tsx` | `ActivityCard.test.tsx` | Implementert og verifisert i produksjonsbygget | Gjelder de rettede formatererne |
| Tredemølle er ikke 404 | `comparable_session_service.py` | sammenligningstester | Implementert og verifisert. API returnerte `not_applicable`, siden viste forklaring | Klassifiseringstekst er rettet til norsk på den sjekkede siden |
| Analyseperiode, fordypning, refresh, bokmerke | analyseruter og query-parametre | eksisterende frontendtester | Implementert, men ikke tilstrekkelig verifisert for alle filterkombinasjoner | Sammenhenger kan ha ulik `period` i URL og API samtidig som datoene beholdes |
| Natt og døgn | `health_timeline_read.py`, nattvisning | `test_health_timeline.py` | Implementert og verifisert for dato, spor og aktivitet. Døgnlesing ble rask etter avgrensningen | Tooltip-tidspunkter er ikke kontrollert ved hover. Pulsdekning kan være delvis |
| Datakvalitet fra analyse | kvalitetsside, `analysis-basis`, reparasjonsjobb | kvalitetstester, live reparasjon | Implementert og verifisert for forhåndsvisning. Live reparasjon fylte skritt, intensitetsminutter og enkelte søvn- og HRV-aggregater | Tidsserier for puls, søvn, respirasjon, SpO2 og stressdetalj kom bare fra 1. august 2026. Eldre aktivitetsfelt manglet i Garmin-sammendraget |
| Personal API uten nøkkel | `garmin_personal_auth.py`, sammenligningsmodus | `test_garmin_personal_api.py` | Implementert og verifisert for manglende konfigurasjon. Windows-tokenfil får ACL i stedet for Unix-modus 0600 | Live Personal API er ikke verifisert her |
| Cache og dataversjon | `idx_activities_data_version`, helses `updated_at` | `test_page_read_performance.py` | Implementert og verifisert på isolert kopi for søvn, HRV, stress, Body Battery og aktivitetspuls når `updated_at` oppdateres | FIT-etterfylling og algoritmeversjon ble ikke kjørt som live dataendring |
| Vanlige lokale lesekall under 500 ms | covering index, today/plan/health-ruter | ytelsesmåling n=20 | Implementert og verifisert for de målte kallene etter rettelsen | Historisk plan var tregere, p95 158,5 ms, fortsatt under 500 ms |
| Første nyttige innhold under 1 s | produksjonsbygg, lagrede resultater | navigasjonsmåling | Implementert og verifisert for I dag etter omstart | Gjelder lagrede lokale data, ikke første beregning uten resultat |
| Mobil og tastatur | eksisterende layout | manuell kontroll ved 375, 390, 768 og 1440 | Delvis verifisert. Ingen horisontal sidescroll på de åpnede sidene | Fokusretur etter dialog er ikke tilstrekkelig verifisert. Noen kildetekster er fortsatt engelske |

## 4. Verifiserte brukerflyter

Kontrollen brukte produksjonsbygget på port 3001 mot den isolerte databasen. Personlige måleverdier er ikke gjengitt.

**I dag.** Siden åpnet med lagrede data. Siste aktivitet, dagsstatus, anbefaling og uke var synlige. Etter omstart ble lagret resultat lest på nytt. Gjeldende uke hadde ingen lagrede planøkter fordi den aktive planen startet 25. desember og gjelder til og med søndag i den uken. I dag og Plan viste begge tom gjeldende uke.

**Plan.** Åpning endret ikke planantallet. Historiske API-datoer 25.–27. desember returnerte fredagsplanen, etter rettelsen bare fredag–søndag. Fremtidig `target_date` kunne starte coaching-jobber. Senere omstart tømte den minnebaserte køen.

**Aktiviteter.** Liste, aktivitet, sammenligning og avspilling ble åpnet. Samme ID ble beholdt. Oversikten hentet ikke detaljer. Graf-fanen gjorde det. Tilbake til liste fungerte. Avspilling uten GPS-spor viste etter rettelsen ikke «Kjent posisjon».

**Analyse.** Form, Belastning, Restitusjon og Sammenhenger ble åpnet. Periodebytte på Belastning oppdaterte URL og kall. Fordypning ble åpnet, lukket og åpnet igjen. Direkte lenke, refresh og bokmerke `/training-stress` ble kontrollert.

**Natt og døgn.** Natt ble åpnet fra datoen. Visningsdato var oppvåkningsdato, og tidsrommet krysset midnatt. Søvnstadier og HRV var tilgjengelige. Puls kunne være delvis. Døgnvisning brukte lokal kalenderdato og viste tilknyttet aktivitet.

**Datakvalitet.** Kvalitetssiden ble åpnet fra et nattintervall. Forhåndsvisning med `allow_garmin=false` var skrivebeskyttet og gjorde ingen Garmin-kall. Etter kontrollen ble automatisk reparasjon kjørt mot brukerens database. Se avsnitt 13.

**Personal API.** Uten nøkkel startet eksisterende lesing. Sammenligning var ikke tilgjengelig. Dette er ikke live-verifikasjon av Personal API.

## 5. Feil som ble funnet og rettet

| Feil | Brukerbetydning | Filer |
| --- | --- | --- |
| Personal API-token testet Unix-modus på Windows | Tokenfilen ble ikke bekreftet privat på Windows | `garmin_personal_auth.py`, `test_garmin_personal_api.py` |
| Dataversjon skannet fete aktivitetsrader | Vanlige lesekall kunne bruke rundt et halvt sekund bare på versjon | `b3c8e1a70d42_add_activity_data_version_index.py`, `activity.py`, `test_alembic_migrations.py`, `test_page_read_performance.py` |
| Tempo kunne vise 60 sekunder | Liste og I dag kunne vise ugyldig tempo | `ActivityCard.tsx`, `ActivityAnalytics.tsx`, `AdvancedRunningView.tsx`, `cockpitUtils.ts`, `ActivityCard.test.tsx` |
| Tredemølle ga engelsk 422 og sammenligning 404 | Oversikt og sammenligning så ut som manglende aktivitet | `SessionClassificationReview.tsx`, `comparable_session_service.py`, `ComparableSessionsCard.tsx` |
| Døgnlesing lastet alle aktiviteter uten sluttid, inkludert detaljer | Døgnvisning kunne bruke rundt 12 sekunder | `health_timeline_read.py`, `test_health_timeline.py` |
| Plan midt i uken viste rullerende økter etter søndag | I dag, Plan og plan mot gjennomført kunne vise feil dager | `training_plan_store.py`, `plan_dashboard_service.py`, `plan_vs_actual_service.py`, `dashboard_snapshot_service.py`, `page.tsx`, `plan/page.tsx`, `WeeklyPlanStrip.tsx` |
| STALE I dag kunne beholde forrige ukes plan | Brukeren kunne se en plan som ikke lenger gjaldt | `dashboard_snapshot_service.py`, `test_dashboard_fast_path.py` |
| Avspilling merket manglende GPS som kjent posisjon | Kartet sa både at spor manglet og at posisjonen var kjent | `replayInterpolation.ts`, `replayEngine.test.ts` |
| Historisk reparasjon startet helsehenting i 2008 når aktivitetsfelt også var valgt | Kallbudsjettet ble brukt på dager uten helsekilde | `garmin_health_sync.py`, `test_garmin_extended_db_6a.py` |
| Avbrutt reparasjon lot stoppflagget stå | Neste reparasjon ble avbrutt før den startet | `repair_executor.py`, `test_data_repair.py` |
| Aktivitetsetterfylling committed mens SQLite-cursor var åpen | Reparasjonen feilet før manglende aktivitetsfelt ble ferdig gjennomgått | `garmin_health_sync.py`, `test_garmin_extended_db_6a.py` |
| Ukjent anbefalingstype ble vist som `unknown` | Historikken viste engelsk kode | `cockpitUtils.ts`, `RecommendationHistoryPanel.test.tsx` |
| Test for hengende metrikkprosess feilet på coaching-prosess fra `GET /today` | Testen var ikke et bevis på at metrikkjobben hang | `test_sync_responsiveness.py` |

Matematiske definisjoner er ikke endret for å få to visninger til å se like ut. Garmin Training Load og appens belastningsmål er fortsatt ulike størrelser. Training Effect og EPOC er fortsatt ulike felt.

## 6. Testresultater

| Kommando | Resultat | Klassifisering |
| --- | --- | --- |
| Frontend `npm test -- --watchAll=false` | 90 suiter, 475 tester, 2 snapshots, bestått | Bestått etter rettelsene. Jest meldte en worker som ikke avsluttet pent |
| `npx tsc --noEmit` | Bestått | |
| `npm run lint` | Bestått med eksisterende advarsel i `DevelopmentTimeline.tsx` om `useEffect`-avhengighet | Eksisterende advarsel, ikke innført av sluttkontrollen |
| `npm run build` | Bestått | Produksjonsbygg brukt i flytkontrollen |
| Målrettede backendtester for tidslinje, dashboard, plan, sideytelse, Personal API, alembic og synk-respons | 117 bestått | Regresjonstestene for de rettede feilene inngår |
| Tidligere full backendkjøring | 2005 bestått, 1 hoppet over, 9 feilet | 7 `WinError 32` ved sletting av midlertidig jobbdatabase, 1 `WinError 1314` for symlink-rettighet, 1 gjenværende prosess som senere ble forklart som coaching-forhåndsvisning. Windows-oppryddingen er miljøbegrensning, ikke en observert datafeil i appen |

Nye eller utvidede tester ligger i arbeidskopien: alembic-indeks, sideytelse, tidslinje, dashboard, planvindu, aktivitetskort, ukestripe, anbefalingshistorikk og avspillingsinterpolasjon. De inngår i vanlige `pytest`- og frontend-testkommandoer. De er ikke committet.

## 7. Ytelse

Målt etter indeks og tidslinjerettelse, isolert database, n=20, lokale lesekall:

| Kall | p50 ms | p95 ms |
| --- | --- | --- |
| I dag | 49,5 | 52,3 |
| Status | 48,5 | 54,2 |
| Plan | 35,3 | 53,4 |
| Uke | 17,7 | 31,1 |
| Aktiviteter | 32,8 | 42,9 |
| Søvn | 17,7 | 33,9 |
| Døgn | 32,0 | 44,7 |
| Natt | 29,5 | 35,6 |
| Utvikling 14 dager | 50,3 | 52,7 |
| Historisk plan | 78,4 | 158,5 |

Første I dag-kall etter én omstart var 41,8 ms. Første nyttige I dag-navigasjon var 173 ms, med today-API 206 ms og 10 API-kall. Ingen Garmin-kall ble observert i den navigasjonen. Første døgnlesing etter rettelsen var 28,7 ms.

Før indeksen tok aktivitetsaggregatet omtrent 478 ms fordi detaljfeltet er stort. Etter covering index var samme aggregat omtrent 0,8 ms.

Ikke målt i denne kontrollen: minne før og etter gjentatt navigasjon, SQL-antall og FIT-lesinger for tunge operasjoner, køventing og beregningstid for en live coaching-jobb, og lesing under aktiv synk eller reparasjon. Samtidige beregningsprosesser ble ikke telt utover det testene krever.

## 8. Dataintegritet

Kontrollert uten å gjengi personlige verdier:

- Natt dato følger oppvåkningsdato. Døgn følger lokal kalenderdato.
- Lagrede tidsserier er UTC-epoch. Visning bruker `Europe/Oslo` når sone mangler.
- Varighet på aktivitetsoversikt og avspilling kan avvike med ett sekund fordi varighet avrundes og prøvespennet er et annet mål.
- Tempo formateres som min:sek/km etter avrunding av hele sekunder.
- Gyldig 0 og manglende verdi skilles i tidslinjekontrakten. Negative stresskoder tegnes ikke som 0.
- Garmin Training Load og TSS er separate felt. Training Effect kopieres ikke til EPOC.
- Plan mot gjennomført bruker planens vindu til og med søndag i startuken.
- Helsedataversjon følger `updated_at`. En ORM-endring uten oppdatert tidsstempel endret ikke versjonen. Appens skriveveier setter `updated_at`.

Historisk as-of uten fremtidig informasjon er ikke fullstendig fulgt for hver metrikk i denne kontrollen.

## 9. Feil, avbrudd og cache

Bekreftet i kontrollen:

- Omstart med gyldige lagrede resultater kunne lese I dag.
- Vanlig lesing fungerte mens bakgrunn ikke var en forutsetning for siden.
- Jobbprogresjon alene endret ikke dataversjon i den målrettede testen.
- Rettelse av eldre søvn, HRV, stress og Body Battery på en midlertidig kopi ugyldiggjorde berørt helseversjon når `updated_at` ble satt.
- Aktivitetspuls og covering index er dekket av regresjonstest.

Ikke live-kjørt som kontrollerte feil i denne økten: arbeiderkrasj, timeout, databasefeil ved publisering, oppryddingsfeil etter publisering, full kø, rate limit og skjult nettleserfane. Disse punktene hviler på eksisterende tester og er derfor ikke erklært live-verifisert.

## 10. Kjente begrensninger

- Kontrollen er ikke en full live-gjennomgang av alle feilscenarier i punkt C.
- Integrasjonskontrollen forhåndsviste reparasjon. Live reparasjon ble kjørt etterpå og er beskrevet i avsnitt 13.
- Personal API er ikke live-verifisert i den isolerte kontrollen.
- Plan-grensesnittet kan ikke velge historisk dato.
- Noen forklaringer er fortsatt engelske, blant annet `stable_within_noise`, `treadmill_running`, `fitness_equipment` og enkelte coaching-forbehold.
- Body Battery intradag lagres ikke. Døgnsporet har status `not_stored`.
- Reparasjonen henter ikke manglende FIT- eller pulsserier.
- Helsereparasjon går ikke lenger tilbake enn 1. januar 2021 for helsemetrikkene i etterfyllingen.
- Body Battery og egen Body Battery-synk er ikke en del av reparasjonens Garmin-metrikkliste. Hvilepuls kan følge døgnpulssvaret når det feltet finnes.
- Brukerens database var ikke migrert til `b3c8e1a70d42` under ytelsesmålingen.
- Endringene er lokale og ucommittede.

## 11. Gjenstående prioriteringer

1. **Vis gjenværende kildemangler etter reparasjonen i analysene.** Garmin ga ikke tidsserier før august 2026 og ikke Training Effect/Training Load på de gjennomgåtte eldre aktivitetene. Uten forklaring kan tomme grafer se ut som en feilet jobb.
2. **Verifiser coaching-oppdatering i I dag, inkludert feiltilstand og at andre paneler fortsatt virker.** Anbefalingen er sentral på forsiden.
3. **Samstem URL og API-periode på Sammenhenger.** Feil periode kan vise et annet utvalg enn lenken lover.
4. **Gjør gjenstående kildetekster norske der de er eneste forklaring.** Engelske koder er vanskelige å handle på.
5. **Mål lesing under reparasjon og synk på brukerens installasjon etter at data er fylt.** Sluttkontrollens ytelsestall gjelder den isolerte kopien før etterfylling.

## 12. Manuell sjekkliste

1. Start backend og produksjonsfrontend mot egen database.
2. Åpne I dag og bekreft siste aktivitet, anbefaling og uke.
3. Åpne Plan og bekreft samme uke. Bekreft at siden ikke lager en ny plan.
4. Åpne en aktivitet, gå til grafer, sammenligning og avspilling, og gå tilbake til listen.
5. Åpne Analyse, bytt periode, oppdater siden og bruk tilbake-knappen.
6. Åpne en natt og et døgn fra Restitusjon.
7. Åpne datakvalitet, kjør Kontroller data, og start bare reparasjon når forhåndsvisningen ser riktig ut.
8. Bekreft at vanlig navigasjon ikke starter Garmin-synk.

## 13. Reparasjon og etterfylling etter kontrollen

Kjørt mot brukerens database etter at den var sikkerhetskopiert og migrert til `b3c8e1a70d42`. Aktivitetsantallet forble 2289. Personlige måleverdier er ikke gjengitt.

| Felt | Resultat |
| --- | --- |
| Skritt og intensitetsminutter | Etterfylt bakover. Skrittserien starter nå 11. februar 2021. Wellness-rader med skritt: 2140 |
| Søvn- og HRV-aggregat | Små tillegg. Søvnrekker 2714, HRV-rekker 1596 |
| Døgnpuls, søvnstadier, HRV-serie, respirasjon, SpO2, stressdetalj | Garmin returnerte ikke serier for kontrollerte dager før 1. august 2026. Lagrede serier starter fortsatt den datoen |
| Hvilepuls og Body Battery | Starter fortsatt 7. juli 2021. Body Battery-synk for de to siste dagene fant ingen nye data |
| Training Effect og Garmin Training Load | 1451 aktiviteter ble hentet på nytt. Ingen av de manglende feltene fantes i Garmin-sammendraget. Eldste kontrollerte aktivitet hadde puls, men ikke disse feltene |
| TSS | Ikke rekalkulert, fordi inngangsverdiene ikke ble endret. 1815 aktiviteter mangler fortsatt TSS |
| FIT | 131 aktiviteter manglet lagrede FIT-rader. Nedlasting ga 0 vellykkede lagrede serier |

Tre feil ble rettet underveis fordi de stoppet eller feilbrukte reparasjonen: helsevindu uten gulv når aktivitetsfelt var med, stoppflagg som ble liggende etter avbrudd, og SQLite-cursor som ikke tålte commit under aktivitetsgjennomgang.

Full historisk aktivitetsliste ble ikke lastet ned på nytt. FIT-forsøket ble ikke gjentatt, fordi samme 131 aktiviteter fortsatt manglet gyldige rader.

## Vurdering

**Klar med oppgitte begrensninger.**

Vanlig lokal lesing av I dag, Plan, aktiviteter, analyse og natt/døgn fungerte på den isolerte kopien etter rettelsene, og de målte lesekallene lå under de tidligere målene. Flere konkrete regresjoner er rettet og dekket av tester.

Vurderingen er ikke «klar for vanlig bruk» uten forbehold. Reparasjonen ble kjørt, men flere felt kunne ikke fylles lenger tilbake enn Garmin faktisk leverte. Flere feilscenarier er ikke live-kjørt, Personal API er ikke live-verifisert her, og enkelte URL- og tekstfeil gjenstår. Ingen observert feil gjorde lagrede resultater uleselige.
