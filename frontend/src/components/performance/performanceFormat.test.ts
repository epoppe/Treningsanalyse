import { formatPaceFromSpeed, formatSeconds } from "./performanceFormat";

describe("performanceFormat", () => {
  it("formats pace as min:sek/km", () => {
    expect(formatPaceFromSpeed(12)).toBe("5:00 /km");
    expect(formatPaceFromSpeed(12.08)).toBe("4:58 /km");
  });

  it("does not invent a pace for missing speed", () => {
    expect(formatPaceFromSpeed(null)).toBe("–");
  });

  it("formats distance time as min:sek", () => {
    expect(formatSeconds(200)).toBe("3:20");
  });
});
