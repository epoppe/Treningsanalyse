/** Sentrale norske forklaringer for felt som faktisk vises i applikasjonen. */

export type MetricSourceKind =
  | "garmin"
  | "observed"
  | "computed"
  | "estimated"
  | "statistical"
  | "unknown";

export interface MetricExplanation {
  id: string;
  title: string;
  text: string;
  source: MetricSourceKind;
}

export const METRIC_EXPLANATIONS: Record<string, MetricExplanation> = {
  coverage_day: {
    id: "coverage_day",
    title: "Dekning",
    text: "Andelen dager eller aktiviteter i den undersøkte perioden som oppfyller kravene til tilgjengelige data. Dagsdekning betyr at dagen har godkjente data. Dekning gjennom hele døgnet krever i tillegg at tidsserien er komplett nok, uten store hull.",
    source: "computed",
  },
  coverage_missing: {
    id: "coverage_missing",
    title: "Mangler",
    text: "Antall dager eller aktiviteter som mangler nødvendige data. Delvis registrerte dager kan inngå i dette tallet.",
    source: "computed",
  },
  coverage_valid_zero: {
    id: "coverage_valid_zero",
    title: "Gyldig 0",
    text: "Antall registreringer hvor Garmin har levert en gyldig verdi på null. Disse skilles fra manglende registreringer.",
    source: "garmin",
  },
  coverage_first_last: {
    id: "coverage_first_last",
    title: "Første og siste",
    text: "Datoene viser første og siste dag med registrerte data for datatypen, ikke nødvendigvis hele den undersøkte perioden. Når ingen data finnes, brukes perioden som ble undersøkt.",
    source: "computed",
  },
  coverage_source_status: {
    id: "coverage_source_status",
    title: "Kildestatus",
    text: "Statusen sier om lokale data er funnet, delvis funnet eller ikke verifisert. Den sier ikke at Garmin har bekreftet at kilden mangler. Uavklart datagrunnlag vises ikke som bekreftet dekning.",
    source: "computed",
  },
  stress_detail: {
    id: "stress_detail",
    title: "Stress gjennom døgnet",
    text: "Tidsstemplete stressverdier fra Garmin. Viser tilgjengelige målinger gjennom dagen, inkludert perioder utenfor trening.",
    source: "garmin",
  },
  heart_rate_day: {
    id: "heart_rate_day",
    title: "Døgnpuls",
    text: "Registrerte pulsmålinger gjennom døgnet. Dekningen avhenger blant annet av hvor mye klokken har vært i bruk.",
    source: "garmin",
  },
  hrv_night: {
    id: "hrv_night",
    title: "Nattlig HRV",
    text: "Variasjon i tidsintervallet mellom hjerteslag, registrert gjennom natten og oppgitt i millisekunder.",
    source: "garmin",
  },
  steps: {
    id: "steps",
    title: "Skritt",
    text: "Registrerte skritt gjennom dagen. Skritt fra løping kan inngå i totalen.",
    source: "garmin",
  },
  sleep_timeline: {
    id: "sleep_timeline",
    title: "Søvnforløp",
    text: "Registrerte søvnfaser og tidspunkt gjennom natten, inkludert tilgjengelige perioder med våkenhet.",
    source: "garmin",
  },
  intensity_minutes: {
    id: "intensity_minutes",
    title: "Intensitetsminutter",
    text: "Garmins registrering av fysisk aktivitet med moderat eller høy intensitet. Høy intensitet kan være vektet høyere.",
    source: "garmin",
  },
  respiration_day: {
    id: "respiration_day",
    title: "Respirasjon",
    text: "Registrert pustefrekvens, oppgitt som antall åndedrag per minutt.",
    source: "garmin",
  },
  spo2_day: {
    id: "spo2_day",
    title: "SpO2",
    text: "Estimert oksygenmetning i blodet, oppgitt i prosent. Målingene kan påvirkes av sensorkontakt og bevegelse.",
    source: "estimated",
  },
  aerobic_training_effect: {
    id: "aerobic_training_effect",
    title: "Aerob Training Effect",
    text: "Garmins vurdering av hvordan økten påvirker den aerobe kapasiteten. Skalaen går fra 0 til 5.",
    source: "garmin",
  },
  anaerobic_training_effect: {
    id: "anaerobic_training_effect",
    title: "Anaerob Training Effect",
    text: "Garmins vurdering av hvordan økten påvirker evnen til å gjennomføre korte og intensive arbeidsperioder. Skalaen går fra 0 til 5.",
    source: "garmin",
  },
  garmin_training_load: {
    id: "garmin_training_load",
    title: "Garmin Training Load",
    text: "Garmins beregnede treningsbelastning for aktiviteten. Verdien lagres separat fra eksplisitt EPOC.",
    source: "garmin",
  },
  explicit_epoc: {
    id: "explicit_epoc",
    title: "EPOC",
    text: "Estimert ekstra oksygenforbruk etter trening. Feltet fylles bare når en tilstrekkelig dokumentert EPOC-verdi er tilgjengelig.",
    source: "estimated",
  },
  legacy_epoc: {
    id: "legacy_epoc",
    title: "Legacy EPOC",
    text: "Historisk lagret verdi hvor opprinnelig kilde eller måleenhet ikke er tilstrekkelig dokumentert.",
    source: "unknown",
  },
  fit_data: {
    id: "fit_data",
    title: "FIT-data",
    text: "Detaljerte aktivitetsdata fra Garmins originale treningsfil, eksempelvis puls, fart, høyde og løpsdynamikk.",
    source: "garmin",
  },
  vo2max: {
    id: "vo2max",
    title: "VO2max",
    text: "Garmins estimat av maksimalt oksygenopptak, oppgitt i ml/kg/min. Verdien er et modellestimat, ikke en laboratoriemåling.",
    source: "estimated",
  },
  lactate_threshold: {
    id: "lactate_threshold",
    title: "Laktatterskel",
    text: "Garmins estimerte terskelfart eller terskelpuls lagret på aktiviteten. Dette er ikke en direkte laktatmåling.",
    source: "estimated",
  },
  lt1: {
    id: "lt1",
    title: "LT1",
    text: "Estimert første laktatterskel. Applikasjonen bruker målt, historisk eller annen tilgjengelig evidens først, og 85 % av historisk LT2-puls bare som siste tilnærming.",
    source: "estimated",
  },
  lt2: {
    id: "lt2",
    title: "LT2",
    text: "Estimert andre laktatterskel, vanligvis historisk terskelpuls fra Garmin. Intensitet over LT2 regnes som høy i tresonemodellen.",
    source: "estimated",
  },
  tss: {
    id: "tss",
    title: "TSS",
    text: "Lokalt beregnet treningsbelastning for økten, i TSS-poeng. Importert TSS brukes når den finnes, ellers et estimat når datagrunnlaget er tilstrekkelig. EPOC og Garmin Training Load inngår ikke.",
    source: "computed",
  },
  ctl: {
    id: "ctl",
    title: "CTL",
    text: "Lokalt beregnet langtidsbelastning: 42-dagers eksponentielt glidende snitt av daglig TSS. Høyere verdi betyr mer vedvarende treningsmengde.",
    source: "computed",
  },
  atl: {
    id: "atl",
    title: "ATL",
    text: "Lokalt beregnet korttidsbelastning: 7-dagers eksponentielt glidende snitt av daglig TSS. Verdien reagerer raskt på nylige økter.",
    source: "computed",
  },
  tsb: {
    id: "tsb",
    title: "TSB",
    text: "Lokalt beregnet form som CTL minus ATL. Positiv verdi betyr at korttidsbelastningen er lavere enn langtidsnivået.",
    source: "computed",
  },
  acwr: {
    id: "acwr",
    title: "ACWR",
    text: "Forholdet mellom akutt og kronisk belastning. I applikasjonen kommer verdien fra Garmin der den er tilgjengelig, og beskriver belastningsforhold, ikke skaderisiko alene.",
    source: "garmin",
  },
  training_readiness: {
    id: "training_readiness",
    title: "Training Readiness",
    text: "Garmins dagsformscore basert på blant annet søvn, HRV og form. Dette er en leverandørscore, ikke den interne coaching-heuristikken.",
    source: "garmin",
  },
  body_battery: {
    id: "body_battery",
    title: "Body Battery",
    text: "Garmins energireserve gjennom dagen, på skalaen 0–100. Verdien er et Garmin-estimat og påvirkes av søvn, stress og aktivitet.",
    source: "estimated",
  },
  hrv: {
    id: "hrv",
    title: "HRV",
    text: "Nattlig hjertefrekvensvariasjon, vanligvis RMSSD i millisekunder. Enkeltdager varierer; sammenlign mot eget normalnivå.",
    source: "garmin",
  },
  resting_heart_rate: {
    id: "resting_heart_rate",
    title: "Hvilepuls",
    text: "Registrert hvilepuls fra Garmin, oppgitt i slag per minutt. Analysen sammenligner ofte verdien med medianen for de 28 foregående dagene.",
    source: "garmin",
  },
  hr_drift: {
    id: "hr_drift",
    title: "Pulsdrift",
    text: "Lokalt beregnet aerob dekobling: hvor mye forholdet mellom fart og puls endrer seg gjennom økten. Høy drift kan henge sammen med tretthet, varme eller ujevn intensitet.",
    source: "computed",
  },
  running_economy: {
    id: "running_economy",
    title: "Løpsøkonomi",
    text: "Lokalt beregnet forhold mellom løpsfart og puls. Høyere fart ved samme puls kan være forenlig med bedre løpsøkonomi, men terreng og forhold påvirker også.",
    source: "computed",
  },
  speed_at_standardized_hr: {
    id: "speed_at_standardized_hr",
    title: "Fart ved standardisert puls",
    text: "Observert løpsfart på sammenlignbare løpssegmenter ved omtrent samme puls. Høyere fart kan være forenlig med bedre løpskapasitet. Temperatur og andre forhold kan også påvirke resultatet.",
    source: "observed",
  },
  hr_at_standardized_speed: {
    id: "hr_at_standardized_speed",
    title: "Puls ved standardisert fart",
    text: "Observert puls på sammenlignbare løpssegmenter ved omtrent samme fart. Lavere puls kan være forenlig med bedre kapasitet, men dagsform og forhold spiller inn.",
    source: "observed",
  },
  threshold_time: {
    id: "threshold_time",
    title: "Tid nær terskel",
    text: "Lokalt beregnet tid med puls nær historisk terskel. Manglende FIT- eller pulsdata betyr ukjent tid, ikke nødvendigvis at terskeltrening manglet.",
    source: "computed",
  },
  intensity_distribution: {
    id: "intensity_distribution",
    title: "Intensitetsfordeling",
    text: "Fordeling av registrert pulstid under LT1, mellom LT1 og LT2, og over LT2. LT1 er estimert, så fordelingen er en modell, ikke en laboratoriemåling.",
    source: "computed",
  },
  polarized_pattern: {
    id: "polarized_pattern",
    title: "Polarisert treningsmønster",
    text: "Perioder der mesteparten av tiden ligger i lav intensitet og en mindre del i høy intensitet, med lite tid i midtsonen. Klassifiseringen bygger på estimert LT1 og LT2.",
    source: "computed",
  },
  pyramidal_pattern: {
    id: "pyramidal_pattern",
    title: "Pyramidalt treningsmønster",
    text: "Perioder der tiden synker fra lav via moderat til høy intensitet. Sammenligningen med andre mønstre viser historisk samvariasjon, ikke årsak.",
    source: "computed",
  },
  median: {
    id: "median",
    title: "Median",
    text: "Den midterste verdien når alle målingene sorteres. Medianen påvirkes mindre av ekstreme enkeltverdier enn gjennomsnittet.",
    source: "statistical",
  },
  mad: {
    id: "mad",
    title: "MAD",
    text: "Medianen av de absolutte avvikene fra medianen. Viser hvor mye målingene typisk varierer.",
    source: "statistical",
  },
  iqr: {
    id: "iqr",
    title: "Interkvartilbredde",
    text: "Avstanden mellom 25- og 75-persentilen. Beskriver spredningen i de midterste 50 prosentene av observasjonene.",
    source: "statistical",
  },
  spearman: {
    id: "spearman",
    title: "Spearman-korrelasjon",
    text: "Et mål på hvordan to størrelser varierer sammen. Verdien går fra −1 til +1. En sammenheng dokumenterer ikke årsak.",
    source: "statistical",
  },
  stability: {
    id: "stability",
    title: "Stabilitet",
    text: "Stabil retning betyr at Spearman-korrelasjonen beholder samme fortegn når én analyseperiode om gangen utelates. Intervallet er ikke et konfidensintervall.",
    source: "statistical",
  },
  leave_one_out: {
    id: "leave_one_out",
    title: "Leave-one-out",
    text: "Analysen gjentas ved å utelate én observasjon eller periode om gangen. Dette viser hvor avhengig resultatet er av enkeltobservasjoner.",
    source: "statistical",
  },
  data_basis_training_response: {
    id: "data_basis_training_response",
    title: "Datagrunnlag",
    text: "Antallet gjelder gyldige analyseblokker på 70 dager. Minst åtte gyldige blokker kreves. Blokker kan utelates ved manglende segmenter, temperatur, klassifisering eller for liten variasjon.",
    source: "computed",
  },
  observations_analysis_blocks: {
    id: "observations_analysis_blocks",
    title: "Observasjoner",
    text: "Tallet gjelder analyseperioder, ikke enkeltøkter eller målepunkter. Hver blokk sammenligner trening i 28 dager med senere fart ved samme puls.",
    source: "computed",
  },
  observations_session_pairs: {
    id: "observations_session_pairs",
    title: "Observasjoner",
    text: "Tallet gjelder øktpar: en kvalitetsøkt og den påfølgende sammenlignbare løpeturen.",
    source: "computed",
  },
  observations_activities: {
    id: "observations_activities",
    title: "Observasjoner",
    text: "Tallet gjelder aktiviteter, vanligvis løpeturer med tilstrekkelig puls- og fartgrunnlag.",
    source: "computed",
  },
  observations_days: {
    id: "observations_days",
    title: "Observasjoner",
    text: "Tallet gjelder unike kalenderdager med registrerte data.",
    source: "computed",
  },
  status_data_available: {
    id: "status_data_available",
    title: "Data tilgjengelig",
    text: "Lokale data finnes for datatypen. Statusen sier ikke at hver dag eller aktivitet er komplett.",
    source: "computed",
  },
  status_partial_data: {
    id: "status_partial_data",
    title: "Delvis tilgjengelig",
    text: "Noen data finnes, men deler av perioden eller tidsserien er ufullstendig.",
    source: "computed",
  },
  status_not_verified: {
    id: "status_not_verified",
    title: "Ikke verifisert",
    text: "Datagrunnlaget er ikke bekreftet. Dette betyr ikke automatisk at Garmin mangler kilden.",
    source: "unknown",
  },
  status_no_data: {
    id: "status_no_data",
    title: "Ingen registrerte data",
    text: "Ingen lokale registreringer ble funnet for den undersøkte datatypen.",
    source: "computed",
  },
  status_insufficient_data: {
    id: "status_insufficient_data",
    title: "Utilstrekkelig datagrunnlag",
    text: "Det finnes for få gyldige observasjoner til å vise et resultat. Manglende verdi vises ikke som null.",
    source: "computed",
  },
  status_unsupported: {
    id: "status_unsupported",
    title: "Støttes ikke av datakilden",
    text: "Datakilden leverer ikke denne verdien i det tilgjengelige grunnlaget.",
    source: "unknown",
  },
  status_rate_limited: {
    id: "status_rate_limited",
    title: "Midlertidig begrensning hos Garmin",
    text: "Garmin begrenset forespørslene midlertidig. Prøv igjen senere.",
    source: "garmin",
  },
  comparable_sessions: {
    id: "comparable_sessions",
    title: "Sammenlignbare økter",
    text: "Tidligere aktiviteter som ligner denne økten ut fra tilgjengelige opplysninger om blant annet aktivitetstype, distanse, varighet og gjennomføring.",
    source: "computed",
  },
  comparison_heart_rate: {
    id: "comparison_heart_rate",
    title: "Puls over tid",
    text: "Viser hvordan pulsen utviklet seg gjennom de valgte øktene, målt fra hver aktivitets start.",
    source: "garmin",
  },
  comparison_speed: {
    id: "comparison_speed",
    title: "Fart over tid",
    text: "Viser registrert løpsfart ved samme forløpte tid i de valgte aktivitetene.",
    source: "garmin",
  },
  comparison_by_time: {
    id: "comparison_by_time",
    title: "Sammenligning etter tid",
    text: "De valgte øktene vises fra aktivitetens start. Du kan sammenligne puls og fart etter like lang forløpt tid.",
    source: "computed",
  },
  comparison_by_distance: {
    id: "comparison_by_distance",
    title: "Sammenligning etter distanse",
    text: "De valgte øktene vises etter registrert distanse. Du kan sammenligne puls og fart etter like mange tilbakelagte kilometer.",
    source: "garmin",
  },
  comparison_synced_marker: {
    id: "comparison_synced_marker",
    title: "Synkronisert markør",
    text: "Markøren viser samme tidspunkt eller distanse i begge grafene.",
    source: "computed",
  },
  comparison_difference: {
    id: "comparison_difference",
    title: "Forskjell",
    text: "Verdien for den aktuelle økten minus verdien for den tidligere økten.",
    source: "computed",
  },
  comparison_reference: {
    id: "comparison_reference",
    title: "Referanse",
    text: "Alle differanser beregnes mot referanseøkten. Positiv tidsgevinst betyr at sammenligningsøkten brukte kortere tid til samme distanse. Bytte av referanse beregner differansene på nytt uten nye nettverkskall.",
    source: "computed",
  },
  comparison_time_gain: {
    id: "comparison_time_gain",
    title: "Akkumulert tidsgevinst",
    text: "Viser referansens forløpte tid minus sammenligningsøktens forløpte tid ved samme registrerte distanse. Positiv verdi betyr at sammenligningsøkten er raskere. Tiden hentes fra tidsseriene, ikke fra avrundet tempo. Pauser før en distanse inngår i passeringstiden.",
    source: "computed",
  },
  comparison_hr_delta: {
    id: "comparison_hr_delta",
    title: "Pulsforskjell",
    text: "Sammenligningspuls minus referansepuls ved samme distanse. Negativ verdi betyr lavere puls. Manglende puls gir brudd i kurven og erstattes ikke med null. Lavere puls er ikke alene et tegn på bedre form.",
    source: "computed",
  },
  comparison_pace_delta: {
    id: "comparison_pace_delta",
    title: "Tempoforskjell",
    text: "Lokalt tempo beregnes fra tid og distanse i et distansevindu, ikke fra øyeblikksfart. Negativ verdi betyr raskere tempo. Svært lav fart, stopp og urimelige hopp utelates.",
    source: "computed",
  },
  comparison_efficiency_delta: {
    id: "comparison_efficiency_delta",
    title: "Effektivitetsforskjell",
    text: "Viser meter per hjerteslag, beregnet som meter per minutt delt på puls. Dette følger samme forhold som appens efficiency factor, uttrykt per hjerteslag. Prosentforskjellen er sammenligning delt på referanse minus 1. Dette er ikke direkte målt løpsøkonomi eller VO2maks.",
    source: "computed",
  },
  comparison_summary: {
    id: "comparison_summary",
    title: "Oppsummering",
    text: "Oppsummeringen bruker beregnede differanser og faste visningsterskler. Den beskriver de valgte øktene og konkluderer ikke med endret fysisk form.",
    source: "computed",
  },
  comparison_halves: {
    id: "comparison_halves",
    title: "Halvdeler",
    text: "Felles distanse deles på midten. Tidsgevinst, puls, tempo og effektivitet vises for hver halvdel. Høyere fart mot slutten er ikke det samme som redusert cardiac drift.",
    source: "computed",
  },
  comparison_quality: {
    id: "comparison_quality",
    title: "Datakvalitet",
    text: "Kortet viser felles distanse, dekning, temperatur, høydemeter og pauser når verdiene finnes. Manglende temperatur eller høyde tolkes ikke som null forskjell. Rutelikhet vises bare når GPS-sporene er sammenlignet.",
    source: "computed",
  },
  route_similarity: {
    id: "route_similarity",
    title: "Rutelikhet",
    text: "Viser hvor godt GPS-sporene samsvarer geografisk. Beregningen tar hensyn til avstand mellom sporene, geografisk dekning og rekkefølgen på passeringene. En høy score er geometrisk likhet, ikke en sannsynlighet for at rutene er identiske.",
    source: "computed",
  },
  route_gps_quality: {
    id: "route_gps_quality",
    title: "GPS-kvalitet",
    text: "Beskriver hvor komplett og pålitelig GPS-sporet er. Lange avbrudd og urealistiske posisjonshopp reduserer kvaliteten.",
    source: "computed",
  },
  route_comparability: {
    id: "route_comparability",
    title: "Sammenlignbarhet",
    text: "Viser om aktivitetene er tilstrekkelig like til at prestasjonene kan sammenlignes direkte. Motsatt retning og usikre treff inngår ikke i vanlig rangering.",
    source: "computed",
  },
  route_placement: {
    id: "route_placement",
    title: "Plassering",
    text: "Din plassering blant godkjente gjennomføringer av denne ruten med tilsvarende distanse og retning.",
    source: "computed",
  },
  route_coverage: {
    id: "route_coverage",
    title: "Geografisk dekning",
    text: "Andelen av ruten som følger samme geografiske løpstrasé innenfor angitt toleranse.",
    source: "computed",
  },
  route_median_distance: {
    id: "route_median_distance",
    title: "Median GPS-avstand",
    text: "Median geografisk avstand mellom de to GPS-sporene. Lavere verdi betyr bedre geografisk samsvar.",
    source: "computed",
  },
  comparison_segments: {
    id: "comparison_segments",
    title: "Segmenter",
    text: "Hvert segment bruker faktisk passeringstid ved start og slutt. Siste segment kan være kortere og merkes som ufullstendig. Klikk markerer intervallet i differansegrafene.",
    source: "computed",
  },
  comparison_leaderboard: {
    id: "comparison_leaderboard",
    title: "Resultat",
    text: "Parvis modus bruker hvert pars egen felles distanse. Rangeringsmodus bruker samme felles distanse for alle. Markert verdi er observert, ikke nødvendigvis fysiologisk best.",
    source: "computed",
  },
  gps_segment: {
    id: "gps_segment",
    title: "Segment",
    text: "En geografisk definert delstrekning som kan gjenkjennes på tvers av forskjellige løpeturer.",
    source: "computed",
  },
  segment_passage: {
    id: "segment_passage",
    title: "Passering",
    text: "Én komplett gjennomføring av segmentet. En løpetur kan inneholde flere passeringer av samme segment. Antall passeringer, aktiviteter og aktivitetsdager er ulike tall.",
    source: "computed",
  },
  segment_timing: {
    id: "segment_timing",
    title: "Tidspresisjon",
    text: "Viser hvor sikkert start- og sluttidspunktet kan beregnes ut fra GPS-sporet og registreringsfrekvensen.",
    source: "computed",
  },
  segment_distance_before: {
    id: "segment_distance_before",
    title: "Distanse før segment",
    text: "Viser hvor langt du allerede hadde løpt før du startet segmentet. Dette kan påvirke prestasjonen.",
    source: "computed",
  },
  segment_match: {
    id: "segment_match",
    title: "Geografisk samsvar",
    text: "Viser hvor godt det registrerte GPS-sporet følger segmentets definerte geografiske trasé.",
    source: "computed",
  },
  segment_best_time: {
    id: "segment_best_time",
    title: "Beste observerte tid",
    text: "Den raskeste godkjente passeringstiden i tilgjengelig historikk for denne segmentversjonen og løpsretningen.",
    source: "computed",
  },
  performance_speed_at_hr: {
    id: "performance_speed_at_hr",
    title: "Hastighet ved fast puls",
    text: "Viser hvor raskt du har løpt ved en bestemt puls på sammenlignbare strekninger. Verdien kan være observert direkte eller estimert fra historiske data.",
    source: "computed",
  },
  performance_hr_at_speed: {
    id: "performance_hr_at_speed",
    title: "Puls ved fast hastighet",
    text: "Viser hvilken puls du vanligvis har ved en bestemt hastighet. Lavere puls kan indikere bedre aerob prestasjon når forholdene ellers er sammenlignbare.",
    source: "computed",
  },
  performance_durability: {
    id: "performance_durability",
    title: "Durability",
    text: "Beskriver hvordan evnen til å opprettholde løpsprestasjonen endrer seg etter at du allerede har løpt en viss tid eller distanse.",
    source: "computed",
  },
  performance_confidence: {
    id: "performance_confidence",
    title: "Konfidensnivå",
    text: "Viser hvor godt datagrunnlaget støtter resultatet. Antall aktiviteter, variasjon og sammenlignbarhet påvirker vurderingen.",
    source: "statistical",
  },
  performance_peak: {
    id: "performance_peak",
    title: "Historisk toppnivå",
    text: "Den sterkeste dokumenterte perioden i tilgjengelig historikk som oppfyller kvalitetskravene.",
    source: "statistical",
  },
  performance_interval: {
    id: "performance_interval",
    title: "Usikkerhetsintervall",
    text: "Viser usikkerheten i det beregnede estimatet under metodens forutsetninger. Et bredt intervall betyr at resultatet er mindre presist.",
    source: "statistical",
  },
  performance_distance: {
    id: "performance_distance",
    title: "Standarddistanse",
    text: "Viser observerte tider på geografiske segmenter med omtrent samme lengde. 600 meter er et eget valg og er ikke det samme som 600 sekunder på varighetskurven.",
    source: "observed",
  },
  performance_efficiency: {
    id: "performance_efficiency",
    title: "Aerob effektivitet",
    text: "Indirekte indikator på forholdet mellom løpshastighet og puls, vist som meter per hjerteslag. Dette er ikke laboratoriemålt løpsøkonomi.",
    source: "computed",
  },
  status_temporary_error: {
    id: "status_temporary_error",
    title: "Midlertidig feil",
    text: "Hentingen feilet midlertidig. Dette er en teknisk feil, ikke et målt nullresultat.",
    source: "unknown",
  },
};

export function metricExplanation(id: string): MetricExplanation | undefined {
  return METRIC_EXPLANATIONS[id];
}
