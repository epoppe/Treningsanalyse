# Dagsråd på I dag

Kartlegging 1. januar 2027. Ingen ny Garmin-konto er live-verifisert i denne leveransen. Produksjonskilden er fortsatt `python-garminconnect`. Personal API er ikke tatt i bruk for dagsrådet.

## Hva som styrer rådet

Appens vurdering av dagsform vektes fortsatt 70 % form/TSB, 15 % søvn og 15 % HRV. Vektene er ikke endret. TSB dominerer derfor scoren. En natt med lav søvn eller lav HRV kan bare flytte totalen med inntil 15 poeng hver, mens et fall i TSB kan alene presse vurderingen under hvilegrensen. Søvn og HRV virker i tillegg som egne sperrer mot hard trening. Den samme informasjonen telles ikke på nytt som uavhengig evidens.

Rådet skiller mellom:

- forhold som utelukker økter, for eksempel hvilegrense, sykdom meldt samme dag, eller hard økt allerede gjennomført
- signaler som senker intensitet eller varighet
- prioritering fra ukeplan og mål
- manglende opplysninger

Manglende HRV gir ikke automatisk hvile. Lav støtte for intervaller er ikke i seg selv hvile.

Dagsjekken er valgfri. Et lagret svar inngår i snapshot-versjonen og kan sperre hard trening eller hvile ved lavt overskudd, tunge bein, smerte over 5 eller sykdom meldt samme dag. Forklaringen viser de konkrete svarene og tidspunktet.

Hvis ukeplanen foreslår en annen økt enn dagens råd, står det i hele vurderingen. Planen overstyrer ikke målte begrensninger.

## Garmin-data

| Signal | Innhenting | Dekning i lokal database 1. januar 2027 | Brukt i dagsrådet | Merknad |
| --- | --- | --- | --- | --- |
| Søvnscore og varighet | garminconnect | 2718 netter, 1912 med score. Siste natt score 52 og 5,7 timer | Ja, via appens dagsform og forklaring | Personlig sammenligning skjer på rå Garmin-skala |
| Nattlig HRV | garminconnect | 1601 netter med RMSSD, siste 29 ms mot 30–39 | Ja | Sammenlignes med Garmin-baseline når den finnes |
| Hvilepuls | garminconnect | 2005 dager, siste 53 | Ja, som avvik fra vanlig nivå | |
| Body Battery | garminconnect dagsaggregat | 2005 dager. Oppvåkningsverdi på 154 dager. I dag start 35, siste 34 | Ja, morgenkrav og forklaring | Ingen intradag-serie for Body Battery i lokal tidsserie |
| Stress | garminconnect | 1847 dager. Detaljert serie på 154 dager. `activity_stress_duration` er tom | Forklaring med måledekning når dagsverdi finnes | Stress utenfor økter kan ikke skilles ut |
| Aerob/anaerob Training Effect | garminconnect | 1210 / 840 aktiviteter | Indirekte, hard økt og siste aktivitet | |
| Garmin Training Load | garminconnect | 840 aktiviteter | Vises ikke som EPOC | Eget felt |
| Restitusjonstid | uthenting finnes, lagres i minutter | 0 av 2291 aktiviteter har verdi | Nei, feltet mangler lokalt | Historisk estimat ved aktivitetsslutt når det senere finnes |
| Søvnbehov og lurer | Personal API-tabell | 0 rader | Nei | Enhet for søvnbehov er ikke bekreftet |
| Garmin Training Readiness | Ikke lagret som eget felt | Appen skriver egen score på noen aktiviteter | Nei | Skal ikke forveksles med appens dagsform |
| SpO2 og respirasjon | Tidsserie finnes | 154 dager | Nei | Brukes ikke til å utlede sykdom |

Manglende klokkestøtte skal ikke stoppe rådet.

## Mølleøkt 31. desember 2026

Aktivitet `25564092579` er lagret som løping på tredemølle. Distanse 1660,6 m. `duration` og `elapsed_duration` er 2548 s, altså 42:28. `moving_duration` er 1072 s. `end_time` mangler. Tempo 25:35/km følger av total varighet delt på lagret distanse. Bevegelsestid ville gitt et annet tempo. Distansen er ikke rettet automatisk. I dag merkes tempoet som usikkert, mens varighet og puls beholdes.

## Versjon

Modellversjonen er `coaching-standard-4`. Dagsjekk, aktivitetsfeedback og vurderingstime inngår i snapshot-versjonen. Historiske lagrede råd skrives ikke om når modellen endres. Vanlig sideåpning leser lokale snapshots og starter ingen Garmin-kall.
