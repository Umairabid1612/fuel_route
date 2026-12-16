import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { FuelGauge } from "@/components/FuelGauge";
import { StopList } from "@/components/StopList";
import type { TripResponse } from "@/api/types";
import success from "../fixtures/frontend/success.json";

function GaugeHarness() {
  const [gallons, setGallons] = useState(50);
  return <FuelGauge gallons={gallons} onChange={setGallons} />;
}

describe("fuel gauge", () => {
  it("keeps presets, the numeric field, and the range in sync", async () => {
    const user = userEvent.setup();
    render(<GaugeHarness />);
    await user.click(screen.getByRole("button", { name: "25%" }));
    expect(screen.getByLabelText("Starting fuel")).toHaveValue(12.5);
    expect(screen.getByRole("slider", { name: "Starting fuel gauge" })).toHaveAttribute("aria-valuenow", "12.5");
    expect(screen.getByText(/125 mi/)).toBeInTheDocument();
    await user.clear(screen.getByLabelText("Starting fuel"));
    await user.type(screen.getByLabelText("Starting fuel"), "10");
    expect(screen.getByRole("slider", { name: "Starting fuel gauge" })).toHaveAttribute("aria-valuenow", "10");
    expect(screen.getByText(/100 mi/)).toBeInTheDocument();
  });

  it("moves with the keyboard", async () => {
    const user = userEvent.setup();
    render(<GaugeHarness />);
    screen.getByRole("slider", { name: "Starting fuel gauge" }).focus();
    await user.keyboard("{ArrowLeft}");
    expect(screen.getByLabelText("Starting fuel")).toHaveValue(49);
  });
});

describe("stop list", () => {
  it("selects a stop from the list", async () => {
    const user = userEvent.setup();
    const trip = success as TripResponse;
    let selected: number | null = null;
    const view = render(
      <StopList
        trip={trip}
        selectedStop={selected}
        onSelectStop={(stop) => {
          selected = stop;
          view.rerender(<StopList trip={trip} selectedStop={selected} onSelectStop={() => undefined} />);
        }}
      />,
    );
    await user.click(screen.getByRole("button", { name: /Fixture Stop North/ }));
    expect(screen.getByRole("button", { name: /Fixture Stop North/ })).toHaveAttribute("aria-current", "true");
    expect(screen.getByText(/not a verified road/)).toBeInTheDocument();
  });
});
