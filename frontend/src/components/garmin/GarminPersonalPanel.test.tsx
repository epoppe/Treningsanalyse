import { render, screen } from "@testing-library/react";
import { GarminPersonalPanel } from "./GarminPersonalPanel";

jest.mock("@/utils/api", () => ({
  api: {
    getGarminPersonalStatus: jest.fn().mockResolvedValue({
      configured: false,
      production_provider: "garminconnect",
      live_verified: false,
    }),
    getGarminPersonalZones: jest.fn().mockResolvedValue({
      zones: [],
      app_reference: { lactate_threshold_heart_rate: 168, note: "Appens soner overskrives ikke." },
    }),
    getGarminPersonalWeight: jest.fn().mockResolvedValue({ measurements: [] }),
    compareGarminPersonal: jest.fn(),
  },
}));

describe("GarminPersonalPanel", () => {
  it("leser lokal status uten å starte sammenligning", async () => {
    render(<GarminPersonalPanel />);
    expect(await screen.findByText(/Produksjonskilde: garminconnect/)).toBeInTheDocument();
    expect(await screen.findByText(/Appens siste terskelpuls: 168 slag\/min/)).toBeInTheDocument();
    expect(screen.getByText(/Ingen Personal API-soner er lagret/)).toBeInTheDocument();
    const { api } = jest.requireMock("@/utils/api");
    expect(api.compareGarminPersonal).not.toHaveBeenCalled();
  });
});
