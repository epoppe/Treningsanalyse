import { render, screen } from "@testing-library/react";
import ActivityDetailsCharts from "@/components/ActivityDetailsCharts";

const chartProps: Array<Record<string, unknown>> = [];

jest.mock("next/dynamic", () => () => {
  const MockChart = (props: Record<string, unknown>) => {
    chartProps.push(props);
    return <div>{String(props.title)}</div>;
  };
  return MockChart;
});

describe("ActivityDetailsCharts", () => {
  it("keeps the existing single-activity charts unchanged", async () => {
    chartProps.length = 0;
    render(
      <ActivityDetailsCharts
        detailsState="ready"
        detailsData={[{ timestamp: "2024-01-01T08:00:00", heart_rate: 140, elapsed_time: 0, speed: 3, altitude: 12 }]}
      />,
    );
    expect(await screen.findAllByText("Puls over tid")).not.toHaveLength(0);
    expect(screen.getAllByText("Fart over tid").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Høydeprofil").length).toBeGreaterThan(0);
    expect(chartProps.map((props) => props.xKey)).toEqual(["timestamp", "elapsed_time", "timestamp"]);
    expect(chartProps.map((props) => props.yKeys)).toEqual([["heart_rate"], ["speed"], ["altitude"]]);
    const speedChart = chartProps.find((props) => Array.isArray(props.yKeys) && props.yKeys[0] === "speed");
    expect((speedChart?.data as Array<{ speed: number }>)[0].speed).toBeCloseTo(10.8);
  });

  it("shows an empty state when altitude is missing", async () => {
    render(
      <ActivityDetailsCharts
        detailsState="ready"
        detailsData={[{ timestamp: "2024-01-01T08:00:00", heart_rate: 140, speed: 3, altitude: null }]}
      />,
    );
    expect(await screen.findByText("Ingen høydedata i FIT-filen for denne aktiviteten.")).toBeInTheDocument();
  });
});
