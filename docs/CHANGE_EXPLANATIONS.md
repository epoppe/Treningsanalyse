# Endringsforklaringer

Brukeren skal kunne se hvorfor et formresultat, en rekord eller en anbefaling har endret seg. Forklaringen bygger på registrerte hendelser, ikke på at to tidsstempler ligger nær hverandre.

## Gjenbruk

- Analysesnapshots i `analysis_result_snapshots` gir forrige og ny formversjon.
- Anbefalingshistorikken i `RecommendationLedgerService` gir forrige og ny anbefaling.
- Rekordhistorikk og `RecordAchievement.achieved_date` / `detected_at` skiller oppnådd og oppdaget tidspunkt.
- «Siden sist» viser forklaringen. Filterbytte alene registreres ikke som formendring.
- Allerede lagrede analysesnapshots, anbefalinger og rekordhistorikk kan forklares uten å rekalkulere hele historikken. Identisk omberegning lager ingen hendelse.

## Kontrakt

En endring lagrer resultattype, stabil id, periode, forrige og ny versjon, sammenlignbare verdier, enhet, beregningstid, algoritmeversjon, årsakskategori, kort norsk forklaring og om årsaken er bekreftet, delvis kjent eller ukjent.

Årsaker registreres når data faktisk skrives:

- ny trening
- nye helsemålinger
- historisk etterfylling
- korrigerte data
- endret klassifisering
- endret mål eller innstilling
- endret beregningsmetode

Flere årsaker kan vises samtidig. Et numerisk avvik fordeles ikke mellom årsaker.

## Terskler

En numerisk endring er visningsverdig når den relative endringen er minst 2 prosent, eller den absolutte endringen er minst 0,05 i resultatets enhet. Tempo må endres minst 2 sekunder per km, puls minst 1 slag, og rekordtid minst 0,05 sekund. Identisk omberegning, vanlig polling og endret visningsformat gir ikke nytt varsel.

Historikk lagres selv når endringen ikke fremheves. En historisk rekord som oppdages ved etterfylling varsles ikke som rekord oppnådd i dag.

## Sammenligning

Resultater sammenlignes bare når periode, enhet og beregningsversjon er kompatible. Ved ny metode vises at verdien ikke kan sammenlignes direkte med forrige versjon. Hele historikken rekalkuleres ikke bare for å lage en forklaring.
