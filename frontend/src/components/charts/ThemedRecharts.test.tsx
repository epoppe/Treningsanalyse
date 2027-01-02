import { render, screen } from "@testing-library/react";
import { Line, LineChart } from "recharts";
import {
  ThemedCartesianGrid,
  ThemedTooltip,
  ThemedXAxis,
  ThemedYAxis,
} from "./ThemedRecharts";

const chartData = [
  { date: "Jan 26", economy: 6.26 },
  { date: "Feb 26", economy: 6.4 },
];

describe("ThemedRecharts", () => {
  it("lar Recharts gjenkjenne rutenett og tooltip", () => {
    expect(ThemedCartesianGrid.displayName).toBe("CartesianGrid");
    expect(ThemedTooltip.displayName).toBe("Tooltip");
  });

  it("viser loddrett musestrek og verdier når tooltip er aktiv", () => {
    const { container } = render(
      <LineChart width={400} height={240} data={chartData}>
        <ThemedCartesianGrid vertical={false} />
        <ThemedXAxis dataKey="date" />
        <ThemedYAxis />
        <ThemedTooltip defaultIndex={0} />
        <Line dataKey="economy" name="Løpsøkonomi" stroke="#0369a1" isAnimationActive={false} />
      </LineChart>,
    );

    expect(container.querySelector(".recharts-cartesian-grid")).not.toBeNull();
    expect(container.querySelector(".recharts-tooltip-wrapper")).not.toBeNull();
    expect(container.querySelector(".recharts-tooltip-cursor")).not.toBeNull();
    expect(screen.getByText("Løpsøkonomi")).toBeInTheDocument();
    expect(screen.getByText(/6[.,]26/)).toBeInTheDocument();
  });
});
