# Frontend UX-gjennomgang (7B.14)

Utgangspunkt: `49fb8c7f2e43553d7997f841c8a936817acc0d33` på `main`. Ingen nyere commits hadde løst funnene før denne gjennomgangen.

## Opprinnelig struktur

Applikasjonen hadde fem bunnpunkter på mobil og fire primærlenker pluss «Mer / Data» på desktop. Aktivitetsdetalj, rekorder, formutvikling og datakvalitet lå som lange, fortløpende sider. Rekordoversikten monterte alle rekordspørringer samtidig.

Kartlagte sider: `/`, `/plan`, `/aktiviteter`, `/analyse`, `/activities/[id]`, `/avspilling/[id]`, `/rekorder`, `/formutvikling`, `/segmenter`, `/segmenter/[id]`, `/segmenter/validering`, `/hrv`, `/sovn`, `/body-battery`, `/stress`, `/training-stress`, `/statistikk`, `/synkronisering`, `/daglig-readiness`, `/analytics`, `/ukesanalyse`, `/sammenhenger`, `/training-status`, `/vo2max`.

## Identifiserte svakheter

- Analyse ble markert aktiv på `/rekorder`, `/segmenter` og `/formutvikling`, samtidig som Mer også kunne fremstå aktiv.
- Mer-menyen brukte interne merkelapper som `(legacy)` og `(drill-down)`.
- Mobilmenyen manglet fokusfelle, Escape, fokusretur og scroll-lås.
- Forsiden viste datakvalitet og endringer før dagens anbefalte økt.
- Aktivitetssiden lastet hele FIT-tidsserien ved montering og brukte «Aktivitet {id}» som overskrift.
- Rekordarkivet startet 13 rekordkall, polllet indeksstatus hvert 4. sekund og hadde «Sammenlign» mot `/aktiviteter`.
- Datakvalitet krevde manuell aktivitets-ID og viste rå JSON.
- Flere aktivitetstekster og statusverdier var engelske eller interne enumverdier.
- Tooltip for «Nye siste 90 dager» brukte nøkkelen `record_365`.

## Endret aktivitetsside

Siden er delt i fanene Oversikt, Grafer, Analyse, Sammenlign, Segmenter og Datakvalitet. Toppseksjonen viser navn eller dato, nøkkeltall og handlinger. Full tidsserie lastes først når Grafer eller Sammenlign åpnes. Valgt fane ligger i URL.

## Endret rekordarkiv

Bare synlige faner aktiverer sine spørringer. Oversikt henter oversikt, distanser og indeksstatus. Historikk, rangering og matrise lastes etter eksplisitt valg. Sammenligning peker til aktivitets-ID, og avspilling beholder registrerte start- og sluttgrenser.

## Endret datakvalitetsvisning

Aktiviteter kan velges fra et lett, paginert søk. Resultatet vises som status, dekning og årsak. Rå JSON ligger under «Tekniske detaljer». Avvik med aktivitets-ID er klikkbare.

## URL-basert tilstand

`/rekorder`, `/formutvikling`, `/segmenter`, `/activities/[id]` og `/analyse` leser og skriver relevante parametere. Ugyldige verdier faller tilbake til standard. Hyppige filterendringer bruker `replace`, mens fanebytte bruker `push` der visningen er selvstendig.

## Tilgjengelighet

Mobilmenyen er en modal dialog med fokusfelle, Escape, lukking utenfor og fokus tilbake til Mer-knappen. Faner har `role="tab"` og `aria-selected`. Hovednavigasjon bruker `aria-current`. Manglende målinger vises som «–», ikke 0.

## Gjenværende forbedringsområder

- `/api/dashboard/today` kan fortsatt blokkere den synkrone backend-arbeideren i lang tid. Da blir forsiden stående i lasteskjelett, og andre API-kall venter.
- Aktivitetstype vises fortsatt som kildenøkkel, for eksempel `running`.
- Grafer er ikke fullt standardisert på tvers av alle eldre analysesider.
- Playwright var ikke satt opp i repoet. Nettlesertesten ble kjørt med tilgjengelig nettlesermiljø.
- Før-måling av initial JavaScript-størrelse ble ikke tatt fra et bevart produksjonsbygg.
