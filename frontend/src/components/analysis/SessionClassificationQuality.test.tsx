import { fireEvent, render, screen } from "@testing-library/react";
import type { SessionClassificationQualityPayload } from "@/types/analysis";
import SessionClassificationQuality, {
  confusionSentence,
  formatPercentPoints,
  recallToPercent,
} from "./SessionClassificationQuality";

const qualityCalls: number[] = [];
const refetch = jest.fn();

function emptyTypes(): SessionClassificationQualityPayload["per_session_type"] {
  return [
    "recovery_run",
    "easy_aerobic",
    "long_aerobic",
    "steady",
    "tempo",
    "threshold",
    "vo2_intervals",
    "anaerobic",
    "race",
    "mixed",
  ].map((session_type) => ({
    session_type,
    actual_count: 0,
    predicted_count: 0,
    true_positive: 0,
    false_positive: 0,
    false_negative: 0,
    precision: null,
    recall: null,
    f1_score: null,
  }));
}

function emptyMatrix(): SessionClassificationQualityPayload["confusion_matrix"] {
  const manual = emptyTypes().map((item) => item.session_type);
  const predicted = [...manual, "unknown"];
  const counts: Record<string, Record<string, number>> = {};
  for (const row of manual) {
    counts[row] = {};
    for (const col of predicted) counts[row][col] = 0;
  }
  return { manual_session_types: manual, predicted_session_types: predicted, counts };
}

function bins(overrides: Partial<SessionClassificationQualityPayload["confidence_bins"][number]>[] = []) {
  const defaults = [
    { lower_bound: 0, upper_bound: 0.5, upper_bound_inclusive: false },
    { lower_bound: 0.5, upper_bound: 0.65, upper_bound_inclusive: false },
    { lower_bound: 0.65, upper_bound: 0.8, upper_bound_inclusive: false },
    { lower_bound: 0.8, upper_bound: 0.9, upper_bound_inclusive: false },
    { lower_bound: 0.9, upper_bound: 1, upper_bound_inclusive: true },
  ];
  return defaults.map((bin, index) => ({
    ...bin,
    activity_count: 0,
    mean_confidence: null,
    matched_count: 0,
    observed_agreement_pct: null,
    ...(overrides[index] || {}),
  }));
}

function payload(overrides: Partial<SessionClassificationQualityPayload> = {}): SessionClassificationQualityPayload {
  const matrix = emptyMatrix();
  matrix.counts.threshold.threshold = 15;
  matrix.counts.threshold.vo2_intervals = 4;
  matrix.counts.threshold.unknown = 1;
  matrix.counts.long_aerobic.long_aerobic = 8;
  matrix.counts.long_aerobic.easy_aerobic = 2;
  matrix.counts.easy_aerobic.easy_aerobic = 40;
  matrix.counts.tempo.tempo = 3;
  const types = emptyTypes().map((item) => {
    if (item.session_type === "threshold") {
      return { ...item, actual_count: 20, predicted_count: 16, true_positive: 15, false_negative: 5, recall: 0.75 };
    }
    if (item.session_type === "long_aerobic") {
      return { ...item, actual_count: 10, true_positive: 8, false_negative: 2, recall: 0.8 };
    }
    if (item.session_type === "easy_aerobic") {
      return { ...item, actual_count: 40, true_positive: 40, recall: 1 };
    }
    if (item.session_type === "tempo") {
      return { ...item, actual_count: 3, true_positive: 3, recall: 1 };
    }
    return item;
  });
  return {
    as_of_date: "2026-12-21",
    months: 36,
    start_date: "2023-12-21",
    end_date: "2026-12-20",
    total_running_activity_count: 246,
    reviewed_activity_count: 82,
    unreviewed_activity_count: 164,
    invalid_review_count: 0,
    review_coverage_pct: 33.333,
    confirmed_count: 60,
    corrected_count: 22,
    known_prediction_count: 81,
    unknown_prediction_count: 1,
    missing_prediction_count: 0,
    matched_count: 71,
    mismatched_count: 11,
    agreement_pct: 87.654,
    end_to_end_agreement_pct: 86.585,
    per_session_type: types,
    confusion_matrix: matrix,
    common_confusions: [
      {
        manual_session_type: "threshold",
        predicted_session_type: "vo2_intervals",
        count: 4,
        percentage_of_manual_type: 20,
      },
      {
        manual_session_type: "long_aerobic",
        predicted_session_type: "easy_aerobic",
        count: 2,
        percentage_of_manual_type: 20,
      },
    ],
    unknown_predictions: [
      {
        manual_session_type: "threshold",
        predicted_session_type: "unknown",
        count: 1,
        percentage_of_manual_type: 5,
      },
    ],
    confidence_bins: bins([
      {},
      {},
      { activity_count: 18, matched_count: 13, observed_agreement_pct: 72.222 },
      { activity_count: 32, matched_count: 28, observed_agreement_pct: 87.5 },
      { activity_count: 15, matched_count: 14, observed_agreement_pct: 93.333 },
    ]),
    classifier_versions: [
      { classifier_version: "v1", activity_count: 50, comparable_count: 50, agreement_pct: 84 },
      { classifier_version: "v2", activity_count: 32, comparable_count: 32, agreement_pct: 90 },
    ],
    comparable_review_count: 82,
    data_volume: "MODERATE",
    quality_flags: ["LOW_REVIEW_COVERAGE", "POSSIBLE_SELECTION_BIAS", "MIXED_CLASSIFIER_VERSIONS"],
    ...overrides,
  };
}

const qualityQuery = {
  isLoading: false,
  isError: false,
  error: null as Error | null,
  refetch,
  data: payload() as SessionClassificationQualityPayload | undefined,
};

jest.mock("@/hooks/useAnalysisWorkspace", () => ({
  useSessionClassificationQuality: (months: number) => {
    qualityCalls.push(months);
    return qualityQuery;
  },
}));

beforeEach(() => {
  qualityCalls.length = 0;
  refetch.mockClear();
  qualityQuery.isLoading = false;
  qualityQuery.isError = false;
  qualityQuery.error = null;
  qualityQuery.data = payload();
});

it("viser normal visning med vurderte aktiviteter", () => {
  render(<SessionClassificationQuality />);
  expect(screen.getByText("Hvor godt kjenner appen treningen din?")).toBeInTheDocument();
  expect(screen.getByText("Viser hvor ofte den automatiske økttypen samsvarer med din egen vurdering.")).toBeInTheDocument();
  expect(screen.getByText("87,7 %")).toBeInTheDocument();
  expect(screen.getByText("71 av 81 klassifiserte økter")).toBeInTheDocument();
  expect(screen.getByText("82 av 246 løpeturer")).toBeInTheDocument();
  expect(screen.getByText("33,3 %")).toBeInTheDocument();
  expect(screen.getByText("36 måneder · 21. desember 2023 – 20. desember 2026")).toBeInTheDocument();
  expect(screen.getByText("Terskeltrening")).toBeInTheDocument();
  expect(screen.getByText("75 % – 15 av 20 økter")).toBeInTheDocument();
  expect(screen.queryByText("Restitusjonsløping")).not.toBeInTheDocument();
  expect(qualityCalls[0]).toBe(36);
});

it("viser 100 prosent samsvar", () => {
  qualityQuery.data = payload({
    agreement_pct: 100,
    matched_count: 82,
    known_prediction_count: 82,
    unknown_prediction_count: 0,
    common_confusions: [],
    unknown_predictions: [],
    quality_flags: [],
    data_volume: "MODERATE",
  });
  render(<SessionClassificationQuality />);
  expect(screen.getAllByText("100 %").length).toBeGreaterThan(0);
  expect(screen.getByText("82 av 82 klassifiserte økter")).toBeInTheDocument();
});

it("viser faktisk 0 prosent samsvar", () => {
  qualityQuery.data = payload({
    agreement_pct: 0,
    matched_count: 0,
    known_prediction_count: 12,
    unknown_prediction_count: 0,
    comparable_review_count: 12,
    quality_flags: [],
  });
  render(<SessionClassificationQuality />);
  expect(screen.getByText("0 %")).toBeInTheDocument();
  expect(screen.getByText("0 av 12 klassifiserte økter")).toBeInTheDocument();
  expect(screen.queryByText("Samsvar kan ikke beregnes uten kjente automatiske prediksjoner")).not.toBeInTheDocument();
});

it("viser tom tilstand uten aktiviteter", () => {
  qualityQuery.data = payload({
    total_running_activity_count: 0,
    reviewed_activity_count: 0,
    review_coverage_pct: null,
    agreement_pct: null,
    known_prediction_count: 0,
    data_volume: "NO_DATA",
    quality_flags: [],
  });
  render(<SessionClassificationQuality />);
  expect(screen.getByText("Ingen løpeturer i perioden")).toBeInTheDocument();
  expect(screen.queryByText("0 %")).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Gå til aktiviteter" })).toHaveAttribute("href", "/aktiviteter");
});

it("viser tom tilstand uten vurderinger", () => {
  qualityQuery.data = payload({
    reviewed_activity_count: 0,
    review_coverage_pct: 0,
    agreement_pct: null,
    known_prediction_count: 0,
    unknown_prediction_count: 0,
    matched_count: 0,
    comparable_review_count: 0,
    data_volume: "NO_DATA",
    quality_flags: ["INSUFFICIENT_REVIEWS", "LOW_REVIEW_COVERAGE"],
    common_confusions: [],
    unknown_predictions: [],
    per_session_type: emptyTypes(),
  });
  render(<SessionClassificationQuality />);
  expect(screen.getByText("Begynn å vurdere treningstypene dine")).toBeInTheDocument();
  expect(
    screen.getByText(
      "Bekreft eller korriger økttypen på løpeturene dine. Etter hvert kan du se hvor godt den automatiske klassifiseringen samsvarer med dine egne vurderinger.",
    ),
  ).toBeInTheDocument();
  expect(screen.queryByText("Samsvar")).not.toBeInTheDocument();
  expect(screen.queryByText(/Ingen registrerte forvekslinger/)).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Gå til aktiviteter" })).toHaveAttribute("href", "/aktiviteter");
});

it("skiller bare ukjente prediksjoner fra null prosent", () => {
  qualityQuery.data = payload({
    agreement_pct: null,
    end_to_end_agreement_pct: 0,
    known_prediction_count: 0,
    unknown_prediction_count: 8,
    matched_count: 0,
    comparable_review_count: 8,
    reviewed_activity_count: 8,
    data_volume: "VERY_LIMITED",
    quality_flags: ["INSUFFICIENT_REVIEWS"],
    common_confusions: [],
  });
  render(<SessionClassificationQuality />);
  expect(screen.getByText("—")).toBeInTheDocument();
  expect(screen.getByText("Samsvar kan ikke beregnes uten kjente automatiske prediksjoner")).toBeInTheDocument();
  expect(
    screen.getByText("Ingen kjente automatiske prediksjoner. Algoritmen lagret bare ukjent økttype for de vurderte øktene."),
  ).toBeInTheDocument();
  expect(screen.queryByText("0 %")).not.toBeInTheDocument();
});

it("viser manglende agreement_pct som strek", () => {
  qualityQuery.data = payload({
    agreement_pct: null,
    known_prediction_count: 0,
    unknown_prediction_count: 0,
    missing_prediction_count: 6,
    comparable_review_count: 0,
    reviewed_activity_count: 6,
    data_volume: "NO_DATA",
    quality_flags: ["MISSING_PREDICTION_SNAPSHOTS"],
    common_confusions: [],
    unknown_predictions: [],
  });
  render(<SessionClassificationQuality />);
  expect(screen.getByText("—")).toBeInTheDocument();
  expect(screen.getByText("Manglende sammenligningsgrunnlag. De vurderte øktene mangler lagret automatisk prediksjon.")).toBeInTheDocument();
  expect(screen.queryByText("0 %")).not.toBeInTheDocument();
});

it("konverterer recall fra 0–1 og review_coverage_pct fra 0–100", () => {
  expect(recallToPercent(0.75)).toBe(75);
  expect(formatPercentPoints(33)).toBe("33 %");
  expect(formatPercentPoints(null)).toBe("—");
  render(<SessionClassificationQuality />);
  expect(screen.getByText("75 % – 15 av 20 økter")).toBeInTheDocument();
  expect(screen.getByText("33,3 %")).toBeInTheDocument();
  expect(screen.queryByText("7500 %")).not.toBeInTheDocument();
  expect(screen.queryByText("0,8 %")).not.toBeInTheDocument();
});

it("merker kategorier med få vurderinger", () => {
  render(<SessionClassificationQuality />);
  expect(screen.getByText("Tempoløping")).toBeInTheDocument();
  expect(screen.getByText("Begrenset datagrunnlag")).toBeInTheDocument();
  expect(
    screen.queryByText(
      "Bekreft gjerne også økter som allerede er riktig klassifisert. Det gir et bedre sammenligningsgrunnlag.",
    ),
  ).not.toBeInTheDocument();
});

it("viser veiledning ved få vurderinger", () => {
  qualityQuery.data = payload({
    reviewed_activity_count: 4,
    data_volume: "VERY_LIMITED",
    quality_flags: ["INSUFFICIENT_REVIEWS"],
  });
  render(<SessionClassificationQuality />);
  expect(
    screen.getByText("Bekreft gjerne også økter som allerede er riktig klassifisert. Det gir et bedre sammenligningsgrunnlag."),
  ).toBeInTheDocument();
});

it("beholder retningen på forvekslinger", () => {
  expect(
    confusionSentence({
      manual_session_type: "threshold",
      predicted_session_type: "vo2_intervals",
      count: 4,
      percentage_of_manual_type: 20,
    }),
  ).toBe("4 terskeløkter ble klassifisert som VO2-intervaller.");
  render(<SessionClassificationQuality />);
  expect(screen.getByText("4 terskeløkter ble klassifisert som VO2-intervaller.")).toBeInTheDocument();
  expect(screen.getByText("2 langturer ble klassifisert som rolig løping.")).toBeInTheDocument();
  expect(screen.queryByText("4 VO2-intervalløkter ble klassifisert som terskeltrening.")).not.toBeInTheDocument();
  expect(screen.getByText("1 terskeløkt ble klassifisert som ukjent.")).toBeInTheDocument();
});

it("åpner detaljer med riktig matriseorientering og ukjente prediksjoner", () => {
  render(<SessionClassificationQuality />);
  expect(screen.queryByText("Forvekslingsmatrise")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Vis klassifiseringsdetaljer" }));
  expect(screen.getByText("Forvekslingsmatrise")).toBeInTheDocument();
  expect(screen.getByText("Rader er din registrerte økttype. Kolonner er automatisk økttype.")).toBeInTheDocument();
  const table = screen.getByRole("table", {
    name: "Forvekslingsmatrise med manuell økttype i rader og automatisk økttype i kolonner",
  });
  const headers = Array.from(table.querySelectorAll("thead th")).map((node) => node.textContent);
  expect(headers[0]).toBe("Manuell \\ Automatisk");
  expect(headers).toContain("Ukjent");
  const thresholdRow = Array.from(table.querySelectorAll("tbody tr")).find((row) =>
    row.textContent?.includes("Terskeltrening"),
  );
  expect(thresholdRow).toBeTruthy();
  const cells = Array.from(thresholdRow!.querySelectorAll("td")).map((node) => node.textContent);
  const vo2Index = headers.indexOf("VO2-intervaller") - 1;
  expect(cells[vo2Index]).toBe("4");
  expect(screen.getByText("Samsvar inklusive ukjente prediksjoner")).toBeInTheDocument();
  expect(screen.getByText("Kjente prediksjoner")).toBeInTheDocument();
  expect(screen.getByText("Ukjente prediksjoner")).toBeInTheDocument();
  expect(screen.getByText("Manglende prediksjoner")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Skjul klassifiseringsdetaljer" }));
  expect(screen.queryByText("Forvekslingsmatrise")).not.toBeInTheDocument();
});

it("viser flere algoritmeversjoner uten rangering", () => {
  render(<SessionClassificationQuality />);
  fireEvent.click(screen.getByRole("button", { name: "Vis klassifiseringsdetaljer" }));
  expect(screen.getByText("v1: 50 vurderinger, samsvar 84 %")).toBeInTheDocument();
  expect(screen.getByText("v2: 32 vurderinger, samsvar 90 %")).toBeInTheDocument();
  expect(screen.getByText(/Versjonene vises uten rangering/)).toBeInTheDocument();
});

it("viser klassifiseringsscore uten observasjoner som strek", () => {
  qualityQuery.data = payload({
    confidence_bins: bins(),
  });
  render(<SessionClassificationQuality />);
  fireEvent.click(screen.getByRole("button", { name: "Vis klassifiseringsdetaljer" }));
  expect(screen.getByText("0,65–0,80")).toBeInTheDocument();
  expect(screen.getAllByText("0 økter").length).toBeGreaterThan(0);
  expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  expect(screen.getByText("Scoren uttrykker algoritmens interne vurdering. Den er ikke en kalibrert sannsynlighet.")).toBeInTheDocument();
});

it("viser kvalitetsflagg diskret", () => {
  render(<SessionClassificationQuality />);
  expect(screen.getByText("Resultatet bygger på en begrenset andel av løpeturene dine.")).toBeInTheDocument();
  expect(
    screen.getByText("Hvis du hovedsakelig korrigerer feil, kan samsvaret bli lavere enn det er for alle løpeturene dine."),
  ).toBeInTheDocument();
  expect(screen.getByText("Resultatet inkluderer vurderinger fra flere versjoner av klassifiseringen.")).toBeInTheDocument();
  expect(screen.getByText("Moderat datagrunnlag")).toBeInTheDocument();
});

it("bytter periode", () => {
  render(<SessionClassificationQuality />);
  fireEvent.click(screen.getByRole("button", { name: "6 mnd" }));
  expect(qualityCalls[qualityCalls.length - 1]).toBe(6);
  expect(screen.getByRole("button", { name: "6 mnd" })).toHaveAttribute("aria-pressed", "true");
});

it("navigerer til aktiviteter", () => {
  qualityQuery.data = payload({
    reviewed_activity_count: 0,
    agreement_pct: null,
    data_volume: "NO_DATA",
    known_prediction_count: 0,
  });
  render(<SessionClassificationQuality />);
  expect(screen.getByRole("link", { name: "Gå til aktiviteter" })).toHaveAttribute("href", "/aktiviteter");
});

it("viser API-feil og laster på nytt", () => {
  qualityQuery.isError = true;
  qualityQuery.error = new Error("HTTP 500");
  qualityQuery.data = undefined;
  render(<SessionClassificationQuality />);
  expect(screen.getByText("Kunne ikke hente samsvar for økttyper")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Prøv igjen" }));
  expect(refetch).toHaveBeenCalled();
});

it("viser ingen forvekslinger bare når sammenlignbare økter finnes", () => {
  qualityQuery.data = payload({
    common_confusions: [],
    unknown_predictions: [],
    quality_flags: [],
  });
  render(<SessionClassificationQuality />);
  expect(screen.getByText("Ingen registrerte forvekslinger blant sammenlignbare økter.")).toBeInTheDocument();
});
