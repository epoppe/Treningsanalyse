import { formatLastSyncLabel } from "./lastSyncFormat";

describe("formatLastSyncLabel", () => {
  it("sier fra når ingen synkronisering er registrert", () => {
    expect(formatLastSyncLabel(null)).toBe("Ingen synkronisering er registrert ennå.");
    expect(formatLastSyncLabel(undefined)).toBe("Ingen synkronisering er registrert ennå.");
  });

  it("viser dato og klokkeslett i Europe/Oslo", () => {
    expect(formatLastSyncLabel("2027-01-01T17:13:00+00:00")).toBe(
      "Sist synkronisert: fredag 1. januar 2027 kl. 18:13",
    );
  });
});
