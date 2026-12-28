# Dataavhengigheter for reparasjon

Reparasjon bruker den eksisterende grafen i `app/metrics/dependency_graph.py` og lastmodellen i `TrainingStressService`.

| Endring | Rekalkuleres | Rekalkuleres ikke automatisk |
| --- | --- | --- |
| Aktivitetens varighet, puls eller original TSS | aktivitets-TSS, deretter daglig last, CTL, ATL, TSB og ACWR fra endringsdato gjennom senere lagrede dager | søvn og HRV |
| Ny eller korrigert nattlig HRV eller søvn | dashboard-snapshot ved neste coachingbehov | GPS-segmenter |
| FIT-serie | eksisterende avledede aktivitetsmetrikker i metrikk-grafen | dagsvise helsemål |

CTL/ATL er rekursive. Historisk endring oppdaterer derfor senere dager, ikke bare et fast 30- eller 90-dagers vindu.

Aktivitets-TSS følger gjeldende `TrainingStressService`: original TSS først, deretter varighet og intensitetsfaktor eller forholdet mellom snittpuls og terskelpuls. Eldre `legacy_training_stress_score` brukes ikke som erstatning for gjeldende TSS.

Analysepanelet bruker den eksisterende avhengighetsgrafen når reparasjonen beregner avhengige verdier. Søvn- og HRV-reparasjon rekalkulerer ikke løpssegmenter. Belastningsreparasjon rekalkulerer TSS og daglig last. Formanalysens manglende FIT-serie ligger utenfor dagens reparasjonsmetrikker og merkes derfor som forklaring, ikke som Garmin-henting.

Se også `docs/METRIC_DEPENDENCIES.md` og `docs/INCREMENTAL_COMPUTATION.md`.
