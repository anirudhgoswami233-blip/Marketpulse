import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { MarketStatusList } from "@/components/markets/MarketStatusList";

it("names the holiday under the exchange and still says when it reopens", () => {
  render(
    <MarketStatusList
      markets={[
        {
          exchange: "L", name: "London Stock Exchange", region: "Europe", timezone: "Europe/London",
          local_time: "2026-12-28T13:00:00Z", is_open: false, session: "closed", holiday: "Boxing Day (observed)",
          next_change_at: new Date(Date.now() + 3_600_000 * 19).toISOString(), status_source: "calendar",
        },
      ]}
    />,
  );
  expect(screen.getByText("Holiday")).toBeTruthy();
  expect(screen.getByRole("listitem").textContent).toMatch(/Boxing Day \(observed\) · opens in 1[89]h/);
});
