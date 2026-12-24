import {
  addComparisonSelection,
  comparisonStyle,
  removeComparisonSelection,
  type ComparisonSelection,
} from "./activityComparison";

describe("comparison selection", () => {
  it("adds up to four comparison activities and rejects a sixth activity", () => {
    let selected: ComparisonSelection[] = [];
    for (const id of ["2", "3", "4", "5", "6"]) {
      selected = addComparisonSelection(selected, id, "1", "manual");
    }
    expect(selected.map((item) => item.activityId)).toEqual(["2", "3", "4", "5"]);
  });

  it("rejects duplicates and the reference activity", () => {
    const selected = addComparisonSelection([], "2", "1", "suggested");
    expect(addComparisonSelection(selected, "2", "1", "manual")).toEqual(selected);
    expect(addComparisonSelection(selected, "1", "1", "manual")).toEqual(selected);
  });

  it("keeps an activity color after another activity is removed", () => {
    let selected = addComparisonSelection([], "2", "1", "suggested");
    selected = addComparisonSelection(selected, "3", "1", "manual");
    selected = addComparisonSelection(selected, "4", "1", "manual");
    const kept = selected.find((item) => item.activityId === "4");
    selected = removeComparisonSelection(selected, "3");
    expect(selected.find((item) => item.activityId === "4")?.colorIndex).toBe(kept?.colorIndex);
    expect(comparisonStyle(kept?.colorIndex ?? 0).color).toBe("#7e22ce");
  });
});
