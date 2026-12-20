# Personlig analyse

Fanen Personlig på `/analyse` leser tre endepunkter. De skriver ingenting og bruker bare data til og med valgt dag, eller dagen før for baselines.

- `GET /api/analysis/personal/baselines` — median, MAD og percentiler for HRV, hvilepuls, søvn, Body Battery, puls ved 2,6–3,2 m/s, løpsøkonomi, aerob dekobling og restitusjon etter harde økter. Restitusjon lagres som Garmins minutter og vises i timer. Vinduene er 7, 28, 42 og 90 dager. Vinduet slutter dagen før referansedagen.
  I tillegg sammenlignes puls ved sammenlignbar løpsfart mellom de siste 42 fullførte kalenderdagene og de 42 foregående. Periodene overlapper ikke, og referansedagen er utenfor. Bare utendørs løp med gyldig puls, gyldig fart og minst 20 minutters varighet inngår. Mølle, tydelige konkurransenavn og klassifiserte intervalløkter holdes utenfor. Vanlige øktnavn med ordet «løp» regnes ikke som konkurranse. Matching krever høyst 2 % fartsforskjell og 20 % varighetsforskjell, og bruker ikke puls. Hver økt brukes i ett par. Hovedtallet er medianen av parvise pulsforskjeller; negativ verdi betyr lavere puls i siste periode.
  Kvaliteten er en operativ heuristikk: under 3 par `INSUFFICIENT_DATA`, 3–5 `LOW`, 6–9 `MODERATE`, 10 eller flere `GOOD`. Stor spredning i pulsforskjell, systematisk fartsforskjell, store temperatur- eller stigningsforskjeller og mye manglende kontekst kan nedgradere ett nivå. Ved utilstrekkelig grunnlag trekkes ingen konklusjon om utvikling. Dette er ikke en direkte måling av løpsøkonomi eller VO2max.
- `GET /api/analysis/personal/goals` — estimat for 600 m, 1 km, 5 km, 10 km og halvmaraton. Korte distanser bruker bare observerte løp nær distansen. Halvmaraton bruker ikke kritisk fart.
- `GET /api/analysis/personal/advice` — lagrede anbefalinger mot faktisk økt og senere respons. Resultatet er observasjonelt. Ingen adaptiv modell trenes eller aktiveres.

Sammenlignbare økter på aktivitetsiden bruker bare tidligere økter med samme underlag, og viser usikkerhet når grunnlaget er tynt.
