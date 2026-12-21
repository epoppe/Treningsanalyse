# Tredelt intensitetsfordeling

`GET /api/activities/{activity_id}/threshold-time` returnerer i tillegg det valgfrie objektet `intensity_distribution`. Fordelingen gjelder én løpeaktivitet. Den er ikke en historisk dose-respons-analyse og klassifiserer ikke polarisert eller pyramidal trening.

## Hva som finnes fra før

`LactateThresholdHistory` lagrer LT2 som `lactate_threshold_heart_rate` og kilden i `source`. Tabellen har ingen dokumentert LT1. `thresholds_on_local_day()` estimerer LT1 som `round(LT2 * 0.85, 0)` og runder LT2 med `round(LT2, 0)`. Samme estimat brukes i klassifisering og coaching. Coachingens intensitetsbøtter er ikke endret.

Garmin-kilden er ikke en laboratoriemålt laktatterskel. Estimert LT1 presenteres ikke som direkte målt.

## Beregning

Fordelingen bruker `prepare_hr_timeline()`, samme tidsvekting som `calculate_threshold_time()`: sortering, siste duplikat, faktisk tidsavstand og høyst 5 sekunder mellom sammenhengende målinger. Siste måling gir ingen ekstra varighet.

Områdene følger coachingens grensekonvensjon og er gjensidig utelukkende:

- Lav intensitet: puls til og med LT1
- Moderat intensitet: puls over LT1 og til og med LT2
- Høy intensitet: puls over LT2
- Ukjent: manglende eller ugyldig puls

Prosentene bruker gyldig observert pulstid som nevner. Høy intensitet er samme tid som `above_lt2_time_seconds`. Tid nær LT2 summeres ikke på nytt. Når estimert LT1 er lavere enn 92 prosent av LT2, er tiden nær LT2 en delmengde av moderat intensitet.

Manglende tidsserie gir tomme verdier, ikke null sekunder og ikke en fordeling fra gjennomsnittspuls, økttype, Training Effect, TSS eller aktivitetsnavn. Gyldig null i én sone beholdes som null.

Estimert LT1 flagges med `ESTIMATED_LT1` og gjør ikke gyldige pulsmålinger ubrukelige alene. Den historiske fordelingen, sammenhengen med senere løpsfremgang, den operative sammenligningen av intensitetsmønstre og den diagnostiske sensitiviteten for estimert LT1 er beskrevet i `THRESHOLD_TIME_RESPONSE.md`. Hovedberegningen endrer ikke estimatet `round(LT2 * 0.85, 0)`.

## Visning

Aktivitetsdetaljene viser «Intensitetsfordeling» under tiden nær terskelpuls. Visningen bruker samme API-svar og gjør ikke et nytt kall.
