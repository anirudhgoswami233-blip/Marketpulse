import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AlertsView } from "@/components/alerts/AlertsView";
import type { Alert } from "@/types/api";
import { SESSION, json, mockApi, renderWithAuth } from "./helpers";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));

const priceAlert: Alert = {
  id: 1,
  symbol: "AAPL",
  display_symbol: "AAPL",
  description: "APPLE INC",
  kind: "price_above",
  threshold: "400",
  active: true,
  armed: true,
  last_fired_at: null,
  created_at: "2026-12-01T10:00:00Z",
};

describe("AlertsView", () => {
  it("lists alerts, shows the empty triggers state, and keeps advice out", async () => {
    mockApi({
      "POST /api/v1/auth/refresh": json(SESSION),
      "GET /api/v1/alerts": json([priceAlert]),
      "GET /api/v1/alerts/events": json([]),
    });
    renderWithAuth(<AlertsView />);
    expect(await screen.findByText(/Price rises above 400/)).toBeTruthy();
    expect(await screen.findByText("Nothing has triggered yet")).toBeTruthy();
    expect(screen.queryByText(/\b(buy|sell)\b/i)).toBeNull();
  });
});
