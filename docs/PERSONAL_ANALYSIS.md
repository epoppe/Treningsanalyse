# Personlig analyse

Fanen Personlig på `/analyse` leser tre endepunkter. De skriver ingenting og bruker bare data til og med valgt dag, eller dagen før for baselines.

- `GET /api/analysis/personal/baselines` — median, MAD og percentiler for HRV, hvilepuls, søvn, Body Battery, puls ved 2,6–3,2 m/s, løpsøkonomi, aerob dekobling og restitusjon etter harde økter. Restitusjon lagres som Garmins minutter og vises i timer. Vinduene er 7, 28, 42 og 90 dager. Vinduet slutter dagen før referansedagen.
- `GET /api/analysis/personal/goals` — estimat for 600 m, 1 km, 5 km, 10 km og halvmaraton. Korte distanser bruker bare observerte løp nær distansen. Halvmaraton bruker ikke kritisk fart.
- `GET /api/analysis/personal/advice` — lagrede anbefalinger mot faktisk økt og senere respons. Resultatet er observasjonelt. Ingen adaptiv modell trenes eller aktiveres.

Sammenlignbare økter på aktivitetsiden bruker bare tidligere økter med samme underlag, og viser usikkerhet når grunnlaget er tynt.
