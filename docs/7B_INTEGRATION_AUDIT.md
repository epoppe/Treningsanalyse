# 7B integrasjonsrevisjon

## Utgangspunkt

HEAD ved oppstart var `7119a7653c48a526999fdb19e52289d4e945c830`. Arbeidskopien var ren, og ingen senere commits hadde allerede rettet funnene. Nåværende HEAD er fortsatt samme commit. Endringene ligger ucommitted på arbeidskopien.

Ved siste kontroll var lokal database på Alembic-revisjon `f4b8c21d90ae`. Databasen har 1761 aktiviteter, 37356 rekordkandidater, 1137 prosesserte rekordaktiviteter, 319 rutegrupper, 0 segmenter og 0 segmentpasseringer. Ved den første kontrollen hadde alle lagrede kandidater algoritmeversjon `records-v1`. Etter historisk rekalkulering 25. desember 2026 har arkivet `records-v3`. 1115 aktiviteter mangler `elapsed_duration`, og 646 har verdien.

## Status per funn

| Funn | Status etter konsolidering |
| --- | --- |
| Svak kildehash i `source_hash()` | CONFIRMED, rettet i kode. Historisk arkiv er ikke reindeksert. |
| Idempotenssjekk etter tung kandidatberegning | CONFIRMED, rettet. |
| Pulsintervall dekket når bare ett endepunkt er gyldig | CONFIRMED, rettet. |
| Lineær interpolasjon av kumulativt pulsintegral | CONFIRMED, rettet. |
| Full tidsseriemaske for makspuls per kandidatvindu | CONFIRMED, rettet. |
| Rute bruker elapsed, rekordarkiv bruker duration | CONFIRMED, rettet i kode. Live rutekort kan fortsatt vise duration-fallback når elapsed mangler. |
| Flere commits i samme rekordoppdatering | CONFIRMED, rettet. |
| Rekonstruksjon av prestasjonshendelser kan skjule tidligere dashboardhendelser | CONFIRMED, rettet med stabil `event_key`. |
| Historisk jobb kan ende COMPLETE selv med feil | CONFIRMED, rettet. |
| `activity_adjustment()` returnerte hardkodet utilgjengelig korreksjon | CONFIRMED, beregningsvei finnes. Lokal modellstatus er `INSUFFICIENT_DATA`. |
| Sammenligningskort hentet justering per aktivitet også for observerte verdier | CONFIRMED, rettet. |
| Durability valgte første og siste passering før filtrering | CONFIRMED, rettet. |
| Ulike fortegn for tidsgevinst og tidsledelse | CONFIRMED. Perspektivene er ulike og beholdt, med felles navngitte funksjoner. |
| Segmentrekord godkjent ved `approved or rankable` | CONFIRMED, rettet til `approved and rankable`. Live segmentdata mangler. |
| Prosesslokal rekordcache uten dataversjon | CONFIRMED, nøkkelen inkluderer dataversjon. Cachen er fortsatt prosesslokal. |
| GPS precision/recall mot merket fasit | NEEDS_RUNTIME_VALIDATION. Ingen uavhengig merket fasit og 0 segmenter. |
| Dashboard og sammenlignbare økter innenfor frontend-proxy | NEEDS_RUNTIME_VALIDATION. Målt treghet, se ytelsesrapporten. |

## Gjennomførte forbedringer

- Innholdsbasert kildehash med normaliserte tidsstempler, tall, nullverdier og kolonnerekkefølge. Versjon `records-src-v2`.
- Idempotenssjekk før `extract_activity_candidates()`.
- Felles pulsintegrasjon i `hr_integration.py` med analytisk delintegral.
- Kandidatsøk bruker gjennomsnitt og dekning uten makspuls. Makspuls beregnes for valgt vindu.
- Felles tidsgrunnlag og rutekvalifisering i `ranking_qualification.py`.
- Rekordoppdatering committer kandidater, status, historikk og hendelser samlet. Cache tømmes etter commit.
- Prestasjonshendelser beholder tidligere `historical`, `dashboard_visible` og `created_at` når samme `event_key` kommer tilbake.
- Jobbstatus skiller `COMPLETE_WITH_ERRORS`, `FAILED` og `INTERRUPTED`. Mislykkede aktivitets-ID-er kan behandles på nytt.
- Miljøjustering kan returnere tall når temperatur- eller stigningsmodell er `ACTIVE`. `VALIDATED` alene gir ikke tall. Kombinert korreksjon krever begge aktive modeller. Tempojustering forblir utilgjengelig når bare pulsmodell er validert.
- Sammenligningskortet henter justering først når brukeren velger en justert visning, og da med ett batchkall.
- Durability filtrerer oppvarming, manglende puls og manglende tidligere varighet før tidlig og sen passering velges.
- Segmentrekord krever både `approved` og `rankable`.
- Avspilling navngir referansen i tidsledelse, og mobiloppsettet begrenser kart og resultatliste slik at siden ikke får horisontal overflow.

## Matematikk

Tidsvektet puls bruker lineær interpolasjon bare når begge endepunkter er gyldige og tidssteget er innenfor `max(15 s, 3 * median dt)`. Delintegral:

`h0 * u + 0.5 * (h1 - h0) * u^2 / dt`

Gjennomsnitt beregnes over dekket tid. Dekning er et eget kvalitetsmål. Pulsgrense 145 godkjenner ikke 145,4.

Distansevinduer bruker elapsed time og interpolerte knekkpunkter. HR-søket bruker steg 8 m og lokal forfining 0,5 m. Dette kan i prinsippet gå glipp av et optimum som ligger mer enn ett søkesteg unna både knekkpunkt og grovt vinnerpunkt. Uavhengig referanse på små serier brukes som kontroll.

## Felles tidsgrunnlag

Rangering bruker `elapsed_duration` når den finnes. Ellers brukes `duration` som `duration_fallback`. Duration merkes ikke som elapsed. Når både elapsed og duration-fallback finnes i samme rute, rangeres bare aktivitetene med elapsed, og de andre telles som ekskludert på grunn av inkompatibelt tidsgrunnlag.

Rutestatistikk og ruterekorder bruker samme kvalifisering for sikkerhet, retning, distanseavvik og rundetall.

## Segmentkvalifisering

Et geografisk treff er ikke automatisk rekordgodkjent.

- `approved`: geografisk godkjent passering.
- `rankable`: tidsmessig pålitelig og egnet for rangering.
- Rekordstatus `AUTO_ACCEPTED` krever både `approved` og `rankable`.
- `rejected` gir `REJECTED`.
- Ellers `REVIEW_REQUIRED`.

Manuell godkjenning kan løfte en kandidat, men erstatter ikke den automatiske regelen.

## Transaksjoner

Ordinær aktivitetsoppdatering skriver kandidater, prosesseringsstatus, berørt historikk og prestasjonshendelser i samme transaksjon. Interne hjelpere bruker flush når identiteter må finnes før neste steg. Cache invalideres etter vellykket commit. Ved feil rulles den logiske oppdateringen tilbake. Manuelle godkjenninger, avvisninger og kommentarer slettes ikke ved rekalkulering.

`SKIPPED_TYPE` fjerner tidligere kandidater for aktiviteten og bygger berørt historikk på nytt, slik at en aktivitet som bytter bort fra løping ikke blir stående som rekordgrunnlag.

## Prestasjonshendelser

Historisk beregnet prestasjon, oppnåelsestidspunkt, oppdagelsestidspunkt, dashboardsynlighet og tidligere visning eller avvisning er separate felt. Rekalkulering avstemmer hendelser på `event_key` i stedet for å slette og gjenskape dem ukritisk. Historisk etterimport og modellrevisjon skal ikke lage nye dashboardvarsler for gamle prestasjoner.

## Cache og synk

| Oppstrøms | Avhengig resultat | Invalidasjon |
| --- | --- | --- |
| Aktivitetstidsserie og metadata | Rekordkandidater | Innholdsbasert `source_hash` og prosesseringsstempel |
| Segmentgeometri, godkjenning, retning | Segment- og rutekandidater | `_processing_hash` |
| Rekordprosessering og manuelle overstyringer | Rekord-API | `_data_version` med algoritme, antall, stempel og overstyringer. TTL 30 s |
| Formgrunnlag | Formutvikling | Fingeravtrykk av modellversjon, effort-antall og aktivitetsantall. TTL 300 s |
| Justeringsmodell | Justerings-API og frontend | Modellversjon og `updated_for` i query key |
| Garmin-synk | Rekorder, justeringer, ruter, segmenter, form | `SyncRefreshBridge` invaliderer query keys uten full reload |

Rekordcachen er prosesslokal. Dataversjonen gjør at en ny lesing ikke gjenbruker et gammelt treff etter databaseendring i samme prosess. Flere prosesser deler ikke minnecachen, men de leser samme database.

`invalidate_performance_cache` har ingen kjent kaller. Formcachen lever på fingeravtrykk og TTL.

## Modellstatus

På lokal database ved denne gjennomgangen:

- Temperaturmodell: `INSUFFICIENT_DATA`
- Stigningsmodell: `INSUFFICIENT_DATA`
- Kombinert modell: `INSUFFICIENT_DATA`
- Tempojustering: utilgjengelig
- Modellversjon: `temperature-hr-v2+grade-hr-v1`

Aktivitet 725325623 returnerte null korreksjon med blant annet `MISSING_TEMPERATURE`, `UNDOCUMENTED_TEMPERATURE_SOURCE` og `TEMPERATURE_MODEL_NOT_ACTIVE`. Det er ikke konstruert personlige korreksjoner. Syntetiske tester viser at en aktiv modell gir tall, og at utilstrekkelig grunnlag gir nullverdi med årsak.

## 7B.11B matematiske rettelser

HEAD før og etter arbeidet er `7119a7653c48a526999fdb19e52289d4e945c830`. Rettelsene ligger ucommitted sammen med 7B.11. Algoritmeversjonen er `records-v3`.

| Feil | Status |
| --- | --- |
| Tidligere belastning ble målt til minimumsgrensen | Rettet. `prior_*` er faktisk belastning frem til vinduets start. |
| Manglende optimum når minimumsdistanse ligger mellom målepunkter | Rettet ved å ta med eksakte domenegrenser. |
| Lineær delintegrasjon av puls | Allerede rettet i 7B.11 og verifisert på nytt. |
| Pulsdekning skilte ikke rå måling fra interpolasjon | Rettet. Kvalitet bruker både observert og effektiv dekning. |
| `lowest_hr_at_speed` beregnet ubrukt raskeste vindu | Det ubrukte kallet er fjernet. Søket tar med interpolerte grenser. |
| Sammenhengende utholdenhet registrerte vindu med lang pause | Motoren søker neste gyldige vindu med tidligere pause høyst 120 s og vinduspause høyst 20 s. |

`prior_distance_m`, `prior_elapsed_s` og `prior_pause_seconds` betyr nå faktisk distanse, elapsed tid og pause fra aktivitetens start til rekordvinduets start. Minimumskravene ligger i `minimum_prior_distance_m` og `minimum_prior_duration_s`.

Historisk sammenligning ble kjørt skrivebeskyttet. 1137 prosesserte aktiviteter ble undersøkt. 896 hadde tidsserie. 241 manglet detaljer. Mot arbeidskopien før 7B.11B endret 270 kandidater verdi eller kvalitetsstatus. 156 var pulsbegrensede eller lavpuls, og 114 var utholdenhet. 61 tidligere godkjente kandidater krever nå kontroll. Største endring i registrert rekordtid var 143,31 s. Største endring i beregnet puls var 19,43 slag/min, fordi et annet utholdenhetsvindu ble valgt. Behandlingstiden var 616,0 s før og 596,5 s etter. Den sammenligningen skrev ikke databasen. Arkivet er senere rekalkulert, se avsnittet under.

## 7B.12 matematisk kvalitetssikring

Feilene i `effort_after_distance` og interpolert tidsgrense var allerede rettet i arbeidskopien fra 7B.11B. 7B.12 har ikke endret produksjonsalgoritmen på nytt. Det er lagt til uavhengige referanser, permanente regresjonstester, property-tester og en manuell nivå B-validering. På de 1000 historiske aktivitetene med frø 7119 er største avvik mot referansen 2,27e-13 s for distansevindu og 0 for de øvrige opprinnelige måltallene. Grensetilfellet returnerer 1800 s, 7200 m og 294 s.

## Historisk rekalkulering

25. desember 2026 ble det lokale rekordarkivet rekalkulert med gjeldende `records-v3`-kode. 1137 løpeaktiviteter ble behandlet på 711,8 s uten feil. 896 hadde tidsserie. Kandidatene gikk fra 37356 til 36870. Alle lagrede kandidater har `records-v3`. Dashboard-synlige varsler er fortsatt 0. En sikkerhetskopi ligger i `backend/data/treningsanalyse.pre-records-v3-rebuild.db`.

## Gjenstående begrensninger

- Segmentbiblioteket er tomt, så segmentrekorder og GPS-presisjon kan ikke valideres mot lokale passeringer.
- 8 m-søket er en dokumentert tilnærming.
- Prosesslokale cacher.
- Kildehash leser fortsatt tidsserien, fordi importen ikke lagrer et ferdig innholdsfingeravtrykk.
- `comparable-sessions` klassifiserer opptil 500 aktiviteter og returnerte ikke innen 90 s.
- Dashboard ` /api/dashboard/today` brukte 130645 ms ved første kall etter omstart. Frontend-proxyen avbrøt etter omtrent 30 s, og forsiden viste feiltilstand.
- Full backend-suite på denne Windows-maskinen endte med teardown-feil mot låste SQLite-filer, pluss enkelte tester utenfor 7B-endringene.
- Avspillingsbilderate med fem deltakere er ikke gyldig målt i denne avsluttende kontrollen.
