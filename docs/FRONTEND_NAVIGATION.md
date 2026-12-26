# Frontend-navigasjon (7B.14)

## Ny navigasjonsmodell

Autorativ modell ligger i `frontend/src/content/navigation.ts`.

Primærområder, i rekkefølge:

1. I dag — `/`
2. Plan — `/plan`
3. Aktiviteter — `/aktiviteter`, `/activities/[id]`, `/avspilling/[id]`
4. Analyse — `/analyse`
5. Mer — øvrige bevarte ruter

Bare ett hovedområde er aktivt. `/rekorder`, `/segmenter` og `/formutvikling` hører til Mer. `/analyse?tab=datakvalitet` hører til Analyse.

## Grupper i Mer

Trening og prestasjon:
- Formutvikling
- Mine rekorder
- Mine segmenter
- Løpsøkonomi (`/analyse/lopsokonomi`, med `/ukesanalyse` som kompatibel dyplenke)
- VO₂maks
- Treningsbelastning

Helse og restitusjon:
- HRV
- Søvn
- Body Battery
- Stress
- Dagsform
- Treningsstatus

Data og verktøy:
- Datakvalitet (snarvei til `/analyse?tab=datakvalitet`)
- Synkronisering
- Statistikk
- Avanserte analyser
- Sammenhenger

Alle tidligere ruter er beholdt. Interne merkelapper som `(legacy)` og `(drill-down)` er fjernet fra vanlig navigasjon.

## Mobilmeny

Bunnnavigasjonen er beholdt. Mer åpner en gruppert dialog med korte beskrivelser, fokusfelle, Escape, lukking ved trykk utenfor, fokusretur og bakgrunnslås. Safe-area brukes mot bunnnavigasjonen.

## Analyseformål

| Formål | Primær visning |
| --- | --- |
| Formutvikling | `/formutvikling` |
| Treningsbelastning | `/analyse?tab=utvikling&metrics=fitness.ctl,fitness.atl` |
| Restitusjon | `/analyse?tab=utvikling&metrics=cardio.hrv_7d,fitness.atl` |
| Løpsprestasjon | `/rekorder` |
| Personlige sammenhenger | `/analyse?tab=personlig` |
| Datakvalitet | `/analyse?tab=datakvalitet` |

Eldre analysesider er fortsatt tilgjengelige under Mer.
