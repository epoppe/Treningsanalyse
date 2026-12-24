import { render, screen } from "@testing-library/react";
import ActivityCard from "./ActivityCard";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn() }),
}));

it("viser manglende Training Effect som strek og gyldig null som tall", () => {
  const { unmount } = render(
    <ActivityCard
      activity={{
        activityId: "1",
        activityName: "Testøkt",
        startTimeLocal: "2026-05-20T08:00:00",
        activityType: { typeKey: "running" },
      }}
    />,
  );
  expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  unmount();

  render(
    <ActivityCard
      activity={{
        activityId: "2",
        activityName: "Testøkt",
        startTimeLocal: "2026-05-20T08:00:00",
        activityType: { typeKey: "running" },
        totalTrainingEffect: 0,
        totalAnaerobicTrainingEffect: 0,
      }}
    />,
  );
  const zeroValues = screen.queryAllByText(/0[,.]0/);
  expect(zeroValues.length).toBeGreaterThan(0);
});
