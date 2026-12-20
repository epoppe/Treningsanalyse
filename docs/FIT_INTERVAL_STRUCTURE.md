# Intervallstruktur fra FIT-tidsserie

`analyze_fit_interval_structure` i `backend/app/services/fit_interval_structure_service.py` finner arbeidsdrag og restitusjonsperioder i en allerede normalisert tidsserie. Den leser ikke database, fil eller Garmin, og den skriver ingenting. `SessionClassifierService` bruker den bare når `use_fit_interval_fallback=true` og rundene er utilstrekkelige. Se `docs/FIT_INTERVAL_FALLBACK.md`. Rundebasert struktur fra `docs/INTERVAL_STRUCTURE.md` er uendret.

Versjonen er `fit-work-recovery-v2`. Kilden er `FIT_TIMESERIES`.

## Datagrunnlag

Normaliserte felt, med samme betydning som i FIT-normaliseringen:

- `timestamp`
- `speed` i m/s
- `heart_rate` i slag per minutt
- `distance` i meter, når feltet finnes
- `altitude` i meter, når feltet finnes
- `cadence`, når feltet finnes

Hastighet er hovedsignalet. Puls brukes bare i oppsummeringen av hvert drag. Forsinket puls kreves ikke å følge hastigheten. Manglende puls gjør ikke en tydelig hastighetsstruktur ugyldig, men flagges som `INSUFFICIENT_HR_DATA`.

Manglende distanse blir `distance_meters = None`. Distanse beregnes ikke fra hastighet når distansefeltet mangler.

## Forbehandling

Tidsserien sorteres. Dupliserte tidsstempler beholder siste rad. Manglende tidsstempel, NaN, uendelig og negativ hastighet brukes ikke. Hastighet null er en gyldig stående pause.

Faktisk forløpt tid brukes. Ett punkt per sekund forutsettes ikke. Et gap over 5 sekunder interpoleres ikke og regnes ikke som pause. Arbeidsdrag på hver side av gapet slås ikke sammen. Datadekning måles bare over observert tid mellom punkter som ikke er skilt av et slikt gap.

## Glatting

Hastigheten glattes med tidsbasert rullerende median over 5 sekunder. Hvis den korte medianen avviker mer enn 1,5 m/s fra medianen over 11 sekunder, brukes den lengre medianen i det punktet. Det demper korte GPS-utslag og beholder lengre overganger.

## Arbeid og pause

Referansen er 90-persentilen av glattet fart ved minst 1,0 m/s. Arbeid starter når farten er minst 90 prosent av referansen. Restitusjon starter når farten er høyst 80 prosent av referansen, altså minst 20 prosent reduksjon. Mellom disse grensene beholdes forrige tilstand.

Minimum arbeidsdrag er 60 sekunder. Minimum pause er 20 sekunder. Varigheten måles fram til neste grense, slik at siste måleintervall er med når det ikke er et datagap. Kortere avvik slås sammen med forrige tilstand. Oppvarming før første arbeidsdrag og nedjogging etter siste arbeidsdrag telles ikke som mellomliggende pause.

Minst tre arbeidsdrag og to pauser kreves for tydelig struktur. Arbeidsdrag trenger ikke ha lik fart eller lik varighet.

## Kvalitet

`STRONG`: minst tre arbeidsdrag, pauser mellom dem, minst 80 prosent hastighetsdekning, puls til stede, og ingen vesentlige gap, terrengpåvirkning, stopp-og-kjør eller svak fartskontrast.

`MODERATE`: samme veksling, men minst ett usikkerhetsmoment, eller manglende puls.

`WEAK`: mulige arbeidsdrag uten tilstrekkelig pausemønster.

`UNKNOWN`: for lite hastighetsgrunnlag, eller ingen arbeidsdrag å vurdere.

Fravær av intervallmønster flagges `NO_INTERVAL_PATTERN`. Manglende mulighet til å vurdere strukturen flagges `INSUFFICIENT_SPEED_DATA` og kvalitet `UNKNOWN`.

## Flagg

`CLEAR_WORK_RECOVERY_PATTERN`, `INSUFFICIENT_SPEED_DATA`, `INSUFFICIENT_HR_DATA`, `INSUFFICIENT_WORK_REPEATS`, `WEAK_SPEED_CONTRAST`, `POSSIBLE_TERRAIN_INFLUENCE`, `POSSIBLE_STOP_AND_GO`, `SIGNIFICANT_DATA_GAPS`, `SHORT_SPEED_SPIKES`, `NO_INTERVAL_PATTERN`, `UNORDERED_TIMESERIES`, `DUPLICATE_TIMESTAMPS`, `MISSING_TIMESTAMPS`.

Terreng markeres når minst halvparten av de langsomme punktene med høydedata har absolutt stigning på minst 4 prosent. Det innføres ingen stigningskorreksjon. Stående pauser med svært ulik varighet på arbeidsdragene flagges `POSSIBLE_STOP_AND_GO` og blir ikke `STRONG`.

## Kompatibilitet

Resultatet har `work_bouts` med `duration_seconds`, `average_hr_bpm` og `hr_data_coverage_pct`, og kan sendes til `assess_interval_intensity`. Intensitetsreglene er ikke duplisert. Hvert arbeidsdrag har også start, slutt, distanse, fart, makspuls og dekningen. Hver pause har start, slutt, varighet, fart, puls og `speed_reduction_pct`.

## Validering

Syntetiske standardøkter med tydelige overganger fant riktig antall drag og pauser, og start og slutt innenfor 10 sekunder. Sammenhengende rolig løping, terskel og progressiv løping ble ikke tydelig intervallstruktur.

Lokal database hadde 192 aktiviteter, 0 runder og ingen `activity_details.parquet`. Sammenligning mot rundebasert analyse på reelle FIT-serier ble derfor ikke gjort. Rundebasert struktur er uansett ikke fasit.

## Kostnad

For én aktivitet er glattingen lineær i antall punkter ganger punktene i tidsvinduet. En historisk gjennomgang må lese tidsserien for hver aktivitet. Det er dyrere enn rundebasert analyse og bør ikke kobles inn før klassifiseringen skal bruke kilden.

## Begrensninger

Korte drag under 60 sekunder telles ikke. Et enkelt stopp gir ikke intervallstruktur. Kupert løping kan fortsatt ligne intervaller; terrengflagget senker kvaliteten fra `STRONG`. Pulsforsinkelse kan gjøre senere intensitetsvurdering usikker selv når hastighetsstrukturen er tydelig.
