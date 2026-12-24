import { sourceStatusLabel, sourceStatusTone } from "./sourceStatus";

it("viser norske statuser og unngår grønn tone for uverifisert grunnlag", () => {
  expect(sourceStatusLabel("DATA_AVAILABLE")).toBe("Data tilgjengelig");
  expect(sourceStatusLabel("PARTIAL_DATA")).toBe("Delvis tilgjengelig");
  expect(sourceStatusLabel("NOT_VERIFIED")).toBe("Ikke verifisert");
  expect(sourceStatusLabel("NO_DATA")).toBe("Ingen registrerte data");
  expect(sourceStatusLabel("INSUFFICIENT_DATA")).toBe("Utilstrekkelig datagrunnlag");
  expect(sourceStatusTone("NOT_VERIFIED")).toBe("unknown");
  expect(sourceStatusTone("DATA_AVAILABLE")).toBe("ok");
});
