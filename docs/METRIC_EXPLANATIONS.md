# Metrikkforklaringer

Registeret ligger i `frontend/src/content/metricExplanations.ts`.

Hvert oppslag har fortsatt `id`, `title`, `text` og `source`. Valgfrie felt er `shortText`, `method`, `interpretation`, `limitations`, `dataRequirements`, `unit`, `relatedMetrics` og `documentationLink`.

## Tre nivåer

1. Kort forklaring i tooltip.
2. Les mer i dialog med metode, tolkning og begrensninger.
3. Datagrunnlag vises bare når eksisterende payload allerede har observasjoner, for eksempel i `WhyThisWorkout`. Hover starter ingen nye API-kall.

Tooltip har `role="tooltip"` og ingen fokuserbare kontroller. Les mer åpner en egen dialog.

Forklaringene beskriver repoets faktiske definisjoner, for eksempel lokal CTL/ATL fra daglig TSS og Garmins søvnscore som leverandørscore. Klokkemålinger omtales med begrensninger, uten medisinske diagnoser.
