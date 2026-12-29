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

it("avrunder tempo slik at sekunder ikke blir 60", () => {
  render(
    <ActivityCard
      activity={{
        activityId: "3",
        activityName: "Testøkt",
        startTimeLocal: "2026-05-20T08:00:00",
        activityType: { typeKey: "running" },
        distance: 1000,
        duration: 719.6,
      }}
    />,
  );
  expect(screen.getByText("12:00 m/km")).toBeInTheDocument();
  expect(screen.queryByText("11:60 m/km")).not.toBeInTheDocument();
});
