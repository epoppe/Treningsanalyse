import { activityDisplayName, formatActivityType } from "./activityType";

describe("aktivitetstyper", () => {
  it("viser running som Løping", () => {
    expect(formatActivityType("running")).toBe("Løping");
  });

  it("har forståelig fallback for ukjent kode", () => {
    expect(formatActivityType("mystery_sport")).toBe("Økt");
  });

  it("bevarer brukerdefinert aktivitetsnavn", () => {
    expect(activityDisplayName("Morgenøkt", "running")).toBe("Morgenøkt");
  });
});
