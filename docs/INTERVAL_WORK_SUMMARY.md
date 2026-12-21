# Arbeidsdrag og intensitet

Aktivitetsdetaljen kan vise samlet arbeidstid i allerede identifiserte arbeidsdrag. Målingen gjenbruker `resolve_interval_structure()` og `assess_interval_intensity()`. Den endrer ikke intervalldeteksjon, intensitetsgrenser, historisk LT1 eller LT2, FIT-normalisering eller øktklassifisering.

`GET /api/activities/{activity_id}/classification` returnerer det valgfrie objektet `interval_work_summary`. Samme objekt følger med ved bekreftelse, manuell korrigering og tilbakestilling. Manuell økttype endrer ikke målte arbeidsdrag. En manuelt registrert VO2-økt uten dokumentert intervallstruktur får ikke høyintensiv arbeidstid.

## Tre ulike tidsmål

- Samlet arbeidstid er summen av identifiserte arbeidsdrag. Oppvarming, pauser og nedjogging er ikke med.
- Høyintensiv arbeidstid er den samme samlede arbeidstiden når hele intervallstrukturen er klassifisert som `HIGH_INTENSITY` med kvalitet `STRONG` eller `MODERATE`, strukturen er `STRONG` eller `MODERATE`, og varigheten er komplett. Det betyr ikke at hvert sekund eller hvert drag hadde høy intensitet.
- Registrert tid over historisk LT2 kommer fra `threshold_time_service.py`. Puls reagerer med forsinkelse, så et arbeidsdrag på fire minutter kan ha kortere tid med puls over LT2.

Disse tidene kan overlappe og skal ikke summeres. Ingen av dem er dokumentert tid ved VO2max.

## Varighet og manglende grunnlag

`assess_interval_intensity()` summerer bare drag med kjent varighet. Den interne markeringen `incomplete_work_bouts` fjernes før intensitetsresultatet returneres. Sammendraget leser derfor arbeidsdragene på nytt for varighetskvalitet, uten å endre klassifiseringen.

- `COMPLETE`: alle identifiserte drag har varighet, og `work_duration_seconds` er den samlede arbeidstiden.
- `PARTIAL`: kjent tid ligger i `partial_work_duration_seconds`. Manglende drag fylles ikke inn, og `work_duration_seconds` er tom.
- `INSUFFICIENT`: intervallstrukturen er for svak til å oppgi samlet arbeidstid.
- `UNAVAILABLE`: ingen identifiserte arbeidsdrag, eller historiske terskler mangler.

Manglende grunnlag vises ikke som null minutter. Kjent arbeidstid beholdes når puls mangler. Gjennomsnittspuls konstrueres ikke. Høy intensitet krever eksisterende intensitetsevidens.

Arbeidsdrag returneres med `work_bout_index`, `duration_seconds`, `average_hr_bpm`, `average_speed_mps`, `hr_relative_to_lt2_pct` og `hr_data_coverage_pct`. Rå FIT-tidsserier returneres ikke. Drag over LT2 telles mot drag med gyldig pulsgrunnlag.

Valgt kilde er fortsatt `ACTIVITY_LAPS`, `FIT_TIMESERIES` eller `NONE`. Drag fra flere kilder slås ikke sammen. Klassifiseringskallet bruker samme intervallcache som før. Når FIT-reservekilden er av, leses ikke FIT på nytt for sammendraget.

## Visning

Detaljsiden viser «Arbeidsdrag og intensitet» sammen med øktklassifiseringen. «Vis arbeidsdrag» åpner en tabell uten nye API-kall. Eldre svar uten `interval_work_summary` viser klassifiseringen som før. «Tid nær terskelpuls» er uendret som egen måling.
