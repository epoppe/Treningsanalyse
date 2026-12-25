# Matematisk validering

Denne valideringen sikrer at rekordmatematikk, pulsintegrasjon, utholdenhet, sammenligning og miljøjustering kan kontrolleres automatisk. Produksjonskoden og referanseimplementasjonene er uavhengige. Referansene importerer ikke funksjonene som testes.

## Forutsetninger

- Tidsserier er stykkevis lineære mellom registrerte punkter.
- Distansevinduer bruker elapsed tid. Start på platå er siste tid på startdistansen. Slutt er første tid på sluttdistansen.
- Faste tidsvinduer interpolerer distanse lineært mot tid. Pauser inngår i elapsed tid.
- Puls interpoleres lineært mellom gyldige ankerpunkter når hullet er innenfor `max(15 s, 3 * median dt)`.
- Tidligere belastning måles fra aktivitetens start til det valgte vinduets start.
- Sammenhengende utholdenhet krever tidligere pause høyst 120 s og vinduspause høyst 20 s.

## Referanseimplementasjoner

| Fil | Ansvar |
| --- | --- |
| `backend/tests/reference/distance_reference.py` | Distansevinduer, platåer og historisk `reference_best_600` |
| `backend/tests/reference/duration_reference.py` | Lengste distanse i fast tidsvindu |
| `backend/tests/reference/heart_rate_reference.py` | Analytisk pulsintegral og dekning |
| `backend/tests/reference/durability_reference.py` | Prestasjon etter distanse- eller tidsgrense |
| `backend/tests/reference/comparison_reference.py` | Tidsgevinst, fortegn og additiv temperaturstandardisering |
| `backend/tests/reference/record_math_reference.py` | Eldre tett rutenettreferanse fra 7B.11B |

Den historiske referansen

```python
durations = np.interp(starts + 600, d, t) - np.interp(starts, d, t)
```

gjelder strengt stigende distanse uten pauser. Platå og pauser dekkes av `best_distance_window`.

## Testdata

De 1000 historiske aktivitetene bruker

```python
rng = np.random.default_rng(7119)
t = np.arange(0, 2401, 10, dtype=float)
d = np.r_[0, np.cumsum(10 * rng.uniform(2.5, 4.5, 240))]
```

Hver aktivitet sammenlignes for `best_distance_effort(..., 600)`, `best_duration_effort(..., 600)`, `effort_after_distance(..., 5000, 600)` og `effort_after_duration(..., 1800, 600)`.

Grensetilfellet `series_from_constant_speed(2400, 1, 7)` med distanse interpolert gjennom `(0, 0)`, `(1806, 7224)` og `(2400, 8412)` skal starte på 1800 s og 7200 m og bruke 294 s på 600 m.

Property-testene genererer konstant, økende og synkende fart, platå, pauser, manglende puls, tids- og distanseoffset og ugyldige serier. Hypothesis kjører med `derandomize=True`.

## Toleranser

| Måltall | Klasse | Toleranse | Begrunnelse |
| --- | --- | --- | --- |
| Distansevindu, tid | Eksakt stykkevis lineær | `1e-6 s` | Interpolasjonen er lineær. Avvik over dette er algoritmefeil, ikke støy. |
| Tidsvindu, distanse | Eksakt stykkevis lineær | `1e-6 m` | Samme modell i distanseplanet. |
| Utholdenhet etter grense | Eksakt stykkevis lineær | `1e-6 s` | Kandidatene er knekkpunkter og interpolerte grenser. |
| Tidsvektet puls | Eksakt analytisk integral | `1e-6 slag/min` | Delintegralet er lukket form. |
| Pulsdekning | Andel | `1e-6` | Dekket tid deles på vindustid. |
| HR-cap-søk | Numerisk tilnærming | dokumentert skritt 8 m, forfining 0,5 m | Søket er ikke et fullstendig kontinuerlig optimum. |
| Sensoravbrudd | Sensorusikkerhet | dekning under 0,9 gir kontroll | Manglende puls er ikke en numerisk toleranse. |
| Miljømodell | Modellusikkerhet | ingen operativ korreksjon uten aktiv modell | Utilstrekkelig grunnlag gir strukturert utilgjengelighet. |

Samme toleranse brukes ikke for alle måltall. Avrunding hører hjemme i presentasjon.

## Kjente tilnærminger

- `best_hr_capped_distance` og `lowest_hr_at_speed` skanner med 8 m og lokal forfining 0,5 m.
- Replay og sammenligning interpolerer mellom aksepterte GPS-punkter. Små distanseregresjoner hoppes over i `buildDistanceTrack`.
- Miljøjustering er additiv i puls og gjelder bare innenfor dokumentert gyldighetsområde.

## Pauser og sensoravbrudd

Distanseplatå telles som pause når farten er under 0,5 m/s eller distanseøkningen er høyst 0,2 m. Pausen inngår i elapsed tid og i tidligere belastning frem til faktisk rekordstart.

Puls over et tillatt kort hull kan interpoleres, men observert måledekning telles separat. Ugyldig puls utenfor 40–230 slag/min blir ikke fullverdig målt dekning. Hull over interpolasjonsgrensen gir manglende dekning.

## Nivå A og nivå B

Nivå A kjøres av vanlig pytest og Jest:

```bash
cd backend
PYTHONPATH=. python -m pytest tests/test_mathematical_differential.py tests/property tests/test_record_math_corrections.py -q
cd ../frontend
npx jest --config jest.config.js --watchAll=false src/utils/mathematicalProperties.test.ts
```

Nivå B kjøres manuelt:

```bash
cd backend
PYTHONPATH=. python scripts/validate_mathematical_accuracy.py
```

Nivå B bruker minst 1000 historiske aktiviteter, 4000 opprinnelige sammenligninger, flere registreringsfrekvenser og pauser. Skriptet skriver antall tester, avvik, maksimum, median, 95- og 99-persentil og kjøretid.

## Resultater 25. desember 2026

Målt på lokal Windows-maskin mot arbeidskopien etter 7B.11B. HEAD er `7119a7653c48a526999fdb19e52289d4e945c830`.

På commit `7119a76` før rettelsene:

| Funksjon | Godkjent | Største avvik |
| --- | ---: | ---: |
| `best_distance_effort` | 1000/1000 | 2,27e-13 s |
| `best_duration_effort` | 1000/1000 | 0 |
| `effort_after_distance` | 978/1000 | 1,53643285 s |
| `effort_after_duration` når 1800 s traff et målepunkt | 1000/1000 | 4,55e-13 s |
| Grensetilfelle mellom målepunkter | feil | 3 s, start 1803 s og 7212 m |

Etter rettelsene, nivå B:

| Funksjon | Tester | Avvik | Maks | Median | p95 | p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `best_distance_effort` | 1160 | 0 | 2,27e-13 s | 0 | 0 | 0 |
| `best_duration_effort` | 1040 | 0 | 0 m | 0 | 0 | 0 |
| `effort_after_distance` | 1000 | 0 | 0 s | 0 | 0 | 0 |
| `effort_after_duration` | 1000 | 0 | 0 s | 0 | 0 | 0 |
| `time_weighted_hr` | 1000 | 0 | 0 slag/min | 0 | 0 | 0 |

Nivå A-testen med de 1000 historiske aktivitetene og 4000 sammenligningene brukte 62,5 s i denne kjøringen. Nivå B gjennomførte 5200 sammenligninger på 71,5 s. Grensetilfellet gir nå start 1800 s, startdistanse 7200 m, sluttdistanse 7800 m, sluttid 2094 s og intervalltid 294 s.

## CI

Raske matematiske tester ligger i `backend/tests` og kjøres av eksisterende `backend/scripts/ci_backend.sh`. Frontend-egenskapene kjøres av eksisterende Jest-steg. Det er ikke lagt til en egen workflow. Hypothesis er bare en utviklingsavhengighet i `backend/requirements-dev.txt`. Testdata er syntetiske.

## Historisk arkiv

Etter 7B.12 er det lokale arkivet rekalkulert som historisk jobb. Alle 36870 lagrede kandidater og 1137 prosesserte aktiviteter har `records-v3`. Dashboardet fikk ingen nye synlige varsler.
