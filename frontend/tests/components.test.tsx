import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { MoversTable } from "@/components/markets/MoversTable";
import { heatColor, SectorHeatmap } from "@/components/markets/SectorHeatmap";
import { SearchBox } from "@/components/search/SearchBox";
import { NewsList } from "@/components/stock/StockDetails";
import type { NewsItem } from "@/types/api";
import { PriceTick } from "@/components/ui/PriceTick";
import { ChangeText } from "@/components/ui/primitives";
import { ErrorState, StaleBadge } from "@/components/ui/status";

const refresh = vi.fn();
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh, push }) }));

describe("StaleBadge", () => {
  it("renders nothing for fresh data", () => {
    const { container } = render(<StaleBadge asOf="2026-10-19T14:05:00Z" stale={false} />);
    expect(container.innerHTML).toBe("");
  });

  it("shows 'Data as of' for stale data", () => {
    render(<StaleBadge asOf="2026-10-19T14:05:00Z" stale />);
    expect(screen.getByText(/Data as of/)).toBeTruthy();
    expect(screen.getByText((_, el) => el?.tagName === "TIME")).toBeTruthy();
  });
});

describe("ErrorState", () => {
  it("retries via the provided callback", () => {
    const onRetry = vi.fn();
    render(<ErrorState message="Provider down" onRetry={onRetry} />);
    expect(screen.getByRole("alert").textContent).toContain("Provider down");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("falls back to refreshing the route", () => {
    render(<ErrorState message="Oops" />);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refresh).toHaveBeenCalled();
  });

  it("hides retry for errors that won't change", () => {
    render(<ErrorState message="Not on our plan" retryable={false} />);
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("ChangeText", () => {
  it("never relies on color alone", () => {
    render(<ChangeText change="-1.2" changePct="-0.5" />);
    expect(screen.getByText("▼")).toBeTruthy();
    expect(screen.getByText(/0\.50%/).textContent).toMatch(/[-−]/);
  });
});

describe("SectorHeatmap", () => {
  it("shows an empty state before any prices arrive", () => {
    render(<SectorHeatmap sectors={[{ symbol: "XLK", sector: "Technology", price: null, change_pct: null }]} />);
    expect(screen.getByText("Sector data is loading")).toBeTruthy();
  });

  it("labels each tile with a signed change and arrow", () => {
    render(
      <SectorHeatmap
        sectors={[
          { symbol: "XLK", sector: "Technology", price: "250", change_pct: "-3.02" },
          { symbol: "XLF", sector: "Financials", price: "50", change_pct: "0.45" },
        ]}
      />,
    );
    const links = screen.getAllByRole("link");
    expect(links[0].textContent).toContain("Financials"); // sorted best to worst
    expect(links[1].textContent).toMatch(/▼.*3\.02%/);
  });

  it("maps magnitudes onto the diverging scale", () => {
    expect(heatColor(0.1).background).toBe("var(--div-mid)");
    expect(heatColor(4).background).toBe("var(--div-up-4)");
    expect(heatColor(-1.5).background).toBe("var(--div-down-2)");
  });
});

describe("empty states", () => {
  it("MoversTable", () => {
    render(<MoversTable title="Gainers" movers={[]} />);
    expect(screen.getByText("No gainers right now")).toBeTruthy();
  });

  it("NewsList", () => {
    render(<NewsList items={[]} />);
    expect(screen.getByText("No news in the last 7 days")).toBeTruthy();
  });

  it("NewsList shows the event badge and the headline's next-session reaction", () => {
    const item: NewsItem = {
      id: "1",
      headline: "Apple beats estimates on record revenue",
      summary: "",
      source: "Reuters",
      url: "https://example.test/1",
      image_url: null,
      published_at: "2026-10-15T21:00:00Z",
      category: null,
      related_symbols: ["AAPL"],
      impact: { category: "earnings", category_label: "Earnings", materiality: "high", tone: 1, why: null },
      reaction: { ref_date: "2026-10-15", next_date: "2026-10-16", move_pct: "10.00" },
    };
    render(<NewsList items={[item]} />);
    expect(screen.getByText("Earnings")).toBeTruthy();
    expect(screen.getByText(/High impact/)).toBeTruthy();
    expect(screen.getByText(/10\.00%\s+next session/)).toBeTruthy();
    // Descriptive only: no buy/sell language leaks into the UI.
    expect(screen.queryByText(/\b(buy|sell)\b/i)).toBeNull();
  });
});

describe("PriceTick", () => {
  it("flashes in the direction of a price change, and not on first render", () => {
    const { rerender } = render(<PriceTick value="100.00">$100.00</PriceTick>);
    const el = screen.getByText("$100.00");
    expect(el.className).not.toMatch(/tick-(up|down)/);

    rerender(<PriceTick value="100.50">$100.50</PriceTick>);
    expect(el.classList.contains("tick-up")).toBe(true);

    rerender(<PriceTick value="99.75">$99.75</PriceTick>);
    expect(el.classList.contains("tick-down")).toBe(true);
    expect(el.classList.contains("tick-up")).toBe(false);
  });

  it("keeps tabular numerals so the price doesn't jitter", () => {
    render(<PriceTick value="1">$1.00</PriceTick>);
    expect(screen.getByText("$1.00").classList.contains("tabular")).toBe(true);
  });
});

describe("SearchBox global shortcut", () => {
  it("focuses the input on Ctrl/⌘-K when globalShortcut is set, and shows a hint", () => {
    render(<SearchBox globalShortcut />);
    const input = screen.getByRole("combobox");
    expect(document.activeElement).not.toBe(input);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(document.activeElement).toBe(input);
    // Hint is client-only (useSyncExternalStore); jsdom's UA is non-mac -> "Ctrl K".
    expect(screen.getByText("Ctrl K")).toBeTruthy();
  });

  it("does not register the shortcut without globalShortcut", () => {
    render(<SearchBox />);
    const input = screen.getByRole("combobox");
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(document.activeElement).not.toBe(input);
  });
});

describe("SearchBox command palette", () => {
  it("offers pages on focus and filters them by query", () => {
    render(<SearchBox globalShortcut />);
    const input = screen.getByRole("combobox");
    fireEvent.focus(input);
    // Empty query lists every page under a "Pages" group.
    expect(screen.getByText("Pages")).toBeTruthy();
    expect(screen.getByRole("option", { name: /Screener/ })).toBeTruthy();
    expect(screen.getByRole("option", { name: /Watchlists/ })).toBeTruthy();

    fireEvent.change(input, { target: { value: "scr" } });
    expect(screen.getByRole("option", { name: /Screener/ })).toBeTruthy();
    expect(screen.queryByRole("option", { name: /Watchlists/ })).toBeNull();
  });

  it("navigates to the active page on Enter", () => {
    push.mockClear();
    render(<SearchBox globalShortcut />);
    const input = screen.getByRole("combobox");
    fireEvent.focus(input);
    fireEvent.keyDown(input, { key: "ArrowDown" }); // first page option
    fireEvent.keyDown(input, { key: "Enter" });
    expect(push).toHaveBeenCalledWith("/markets"); // Markets is first in the nav
  });

  it("stays a plain picker (no pages) without globalShortcut", () => {
    render(<SearchBox onSelect={vi.fn()} />);
    const input = screen.getByRole("combobox");
    fireEvent.focus(input);
    expect(screen.queryByText("Pages")).toBeNull();
  });
});
