# Garmin-etterfylling

`GarminHealthSyncService.backfill` teller faktiske kall ved klientgrensen, inkludert feilede forsøk. Budsjettet sjekkes før hver ekstern forespørsel.

Kontrollpunkt nøkles på jobbparametre: periode, valgte metrikker og modus. HRV-jobb og pulsjobb deler ikke fremdrift. Helsedata og aktiviteter har separate faser.

Stopp, budsjett, rate limit og autentiseringsfeil avslutter jobben uten å starte neste nettverksfase. Stoppet jobb merkes ikke som fullført.

`updated_days` teller unike datoer med faktisk endring. Allerede tilgjengelige dager telles separat.

Kall telles ved Garmin-klientgrensen, også når forsøket feiler. Budsjettet sjekkes før hver ekstern forespørsel. Når Garmin tidligere har svart uten data for en metrikk og dato, lagres forsøket og nye kall utsettes med kontrollert backoff.

Eksplisitt EPOC masses ikke nedlastet. Garmin Training Load lagres i eget felt.
