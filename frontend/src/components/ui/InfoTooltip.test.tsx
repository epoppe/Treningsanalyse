import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { InfoTooltip } from "./InfoTooltip";

it("åpner forklaring med mus, tastatur og trykk, og lukker med Escape", async () => {
  const fetchMock = jest.fn();
  const originalFetch = global.fetch;
  global.fetch = fetchMock as typeof fetch;
  render(<InfoTooltip metric="aerobic_training_effect" />);
  const button = screen.getByRole("button", { name: /Aerob Training Effect/ });

  fireEvent.mouseEnter(button);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("Skalaen går fra 0 til 5");
  fireEvent.click(button);
  expect(screen.getByRole("tooltip")).toBeInTheDocument();

  fireEvent.keyDown(window, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("tooltip")).not.toBeInTheDocument());

  fireEvent.focus(button);
  expect(await screen.findByRole("tooltip")).toBeInTheDocument();
  fireEvent.keyDown(window, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("tooltip")).not.toBeInTheDocument());

  fireEvent.click(button);
  expect(await screen.findByRole("tooltip")).toBeInTheDocument();
  fireEvent.mouseDown(document.body);
  await waitFor(() => expect(screen.queryByRole("tooltip")).not.toBeInTheDocument());

  fireEvent.pointerDown(button, { pointerType: "touch" });
  fireEvent.focus(button);
  fireEvent.click(button);
  expect(await screen.findByRole("tooltip")).toBeInTheDocument();
  fireEvent.touchStart(document.body);
  await waitFor(() => expect(screen.queryByRole("tooltip")).not.toBeInTheDocument());

  expect(fetchMock).not.toHaveBeenCalled();
  global.fetch = originalFetch;
});

it("åpner Les mer som dialog uten API-kall", async () => {
  const fetchMock = jest.fn();
  const originalFetch = global.fetch;
  global.fetch = fetchMock as typeof fetch;
  render(<InfoTooltip metric="ctl" />);
  fireEvent.click(screen.getByRole("button", { name: "Les mer" }));
  expect(await screen.findByRole("dialog")).toHaveTextContent("CTL");
  fireEvent.keyDown(window, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(fetchMock).not.toHaveBeenCalled();
  global.fetch = originalFetch;
});
