import {
  formatDistance,
  formatDuration,
  formatHeartRate,
  formatPaceFromSecondsPerKm,
  isValidCustomPeriod,
} from "./displayFormat";
import { statusLabel } from "./statusLabels";

describe("displayFormat", () => {
  it("viser manglende verdier som strek og ikke null", () => {
    expect(formatDistance(null)).toBe("–");
    expect(formatDuration(undefined)).toBe("–");
    expect(formatHeartRate(null)).toBe("–");
    expect(formatDistance(0)).toBe("0 m");
  });

  it("avrunder tempo slik at 4:59,8 blir 5:00", () => {
    expect(formatPaceFromSecondsPerKm(299.8)).toBe("5:00/km");
    expect(formatPaceFromSecondsPerKm(298)).toBe("4:58/km");
  });

  it("validerer egendefinert periode", () => {
    expect(isValidCustomPeriod("2026-01-01", "2026-01-31")).toBe(true);
    expect(isValidCustomPeriod("2026-02-01", "2026-01-01")).toBe(false);
    expect(isValidCustomPeriod("2026-01-01", "")).toBe(false);
  });

  it("oversetter statuskoder til norsk", () => {
    expect(statusLabel("AUTO_ACCEPTED")).toBe("Automatisk godkjent");
    expect(statusLabel("VERIFIED")).toBe("Verifisert");
    expect(statusLabel("REVIEW_REQUIRED")).toBe("Til kontroll");
    expect(statusLabel("INSUFFICIENT_DATA")).toBe("Utilstrekkelig datagrunnlag");
    expect(statusLabel("DIAGNOSTIC_ONLY")).toBe("Kun diagnostisk");
  });
});
