# Én belastningsserie

`activity_tss` er den eneste skalaen som summeres i treningsbelastning. Den
kan være målt, estimert eller utilgjengelig. `activity_load` gir også metode,
kilde og kvalitet. EPOC, Garmin `activityTrainingLoad`, eldre uklassifiserte
poeng og minutter er ikke omregnet til TSS. Ingen av dem fyller hull i serien.

`TrainingStressService.daily_load` beregner lokal kalenderdag, dekning og
tilstand. Den skrivebeskyttede analysen `load-speed-response` leser samme serie for 28-dagers belastningsperioder og erstatter ikke ukjent TSS med null. Se `docs/LOAD_SPEED_RESPONSE.md`. Analysen `threshold-speed-response` bruker samme belastningsperioder og TSS-verdier når den kontrollerer samvariasjon mellom antall terskeløkter og samlet belastning. Se `docs/THRESHOLD_SPEED_RESPONSE.md`. Analysen `vo2-speed-response` bruker de samme TSS-verdiene når den kontrollerer samvariasjon mellom klassifiserte VO2-økter og samlet belastning. Se `docs/VO2_SPEED_RESPONSE.md`. Analysen `easy-volume-speed-response` bruker de samme TSS-verdiene når den kontrollerer samvariasjon mellom rolig løpsvolum og samlet belastning. Se `docs/EASY_VOLUME_SPEED_RESPONSE.md`. Coachingens `banister`-felt er nå en kompatibilitetsvisning:
`load=tss`, `fitness=ctl`, `fatigue=atl`, `performance=form=tsb`. Alle idretter
og mølle teller; møllefilteret gjelder løpsanalysen. Dette erstatter coachingens
tidligere `1−exp(−1/N)` og PPAPs start på den første positive dagsverdien
med felles start og formel fra PPAP-spesifikasjonen §5 (`1/42`, `1/7`).
Det valgte visningsvinduet bestemmer ikke startverdien. Manglende TSB
rapporteres aldri som observert balanse; readiness beholder nøytral
visningsverdi med `is_robust=false`, men coaching får ingen slik score.

`load.acwr` og coachingens diagnostikk bruker en **koblet** 7/28-ratio:
sum siste 7 dager delt på en gjennomsnittsuke (sum siste 28 dager / 4).
Den tidligere ATL/CTL-proxyen og Garmins egne målinger er ikke erstatninger.
Ingen verdi ved mangelfull dekning eller null nevner. Endring mot forrige
uke er et separat forhold mellom to ikke-overlappende vinduer. Foster-monotoni
er snitt / populasjonsavvik, strain er sum × monotoni før avrunding.
Usikre døgn er ikke nuller i disse vinduene; bekreftet hvile er null.

Se `backend/tests/test_load_consumers.py` for eksempler med motstridende
kildeverdier, lokal midnatt, ukjent dekning og bekreftet hvile.
