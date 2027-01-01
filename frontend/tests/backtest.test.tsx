import { readFileSync } from "node:fs";
import path from "node:path";

import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import BacktestPage from "@/app/(site)/backtest/page";
import BriefPage from "@/app/(site)/brief/page";
import SignalsPage from "@/app/(site)/signals/page";
import copy from "@/lib/backtest-results.json";
import { json, mockApi, renderWithAuth } from "./helpers";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/brief",
  useSearchParams: () => new URLSearchParams(),
}));
// Keep the data sections of /signals on their loading skeletons; only the static top of the page is tested here.
vi.mock("next/server", () => ({ connection: () => new Promise(() => {}) }));

const NOTICE = /In our 2014-2025 backtest, these rules did worse than simply holding the same stocks\./;
const props = { params: Promise.resolve({}), searchParams: new Promise<never>(() => {}) };

function expectNotice() {
  const notice = screen.getByText(NOTICE);
  expect(within(notice).getByRole("link").getAttribute("href")).toBe("/backtest");
}

describe("backtest results", () => {
  it("are an exact copy of docs/backtest-results.json", () => {
    const original = readFileSync(path.resolve(__dirname, "../../docs/backtest-results.json"), "utf8");
    expect(copy).toEqual(JSON.parse(original));
  });
});

describe("/backtest", () => {
  it("states the verdict before any table", () => {
    const { container } = render(<BacktestPage />);
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings).toEqual([
      "Verdict",
      "Main results, 2014–2025",
      "95% range of the daily difference",
      "Each period, 2014–2020 and 2021–2025",
      "Limits",
    ]);
    const verdict = screen.getByText(/The rules failed/);
    expect(verdict.compareDocumentPosition(container.querySelector("table")!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(screen.getByText("FAIL")).toBeTruthy();
  });

  it("shows the saved figures for the whole period", () => {
    render(<BacktestPage />);
    const table = screen.getByRole("table", { name: "Results after costs, 2014–2025" });
    const cells = (name: RegExp) =>
      within(within(table).getByRole("row", { name })).getAllByRole("cell").map((c) => c.textContent);
    expect(cells(/^Signal rules/)).toEqual([
      "▲+164.39%", "▲+8.46%", "8.83%", "0.96", "▼-14.06%", "5.04×", "$19,806", "57.1%",
    ]);
    expect(cells(/same cash share/)).toEqual([
      "▲+360.15%", "▲+13.60%", "10.35%", "1.28", "▼-17.30%", "0.39×", "$2,179", "57.1%",
    ]);
  });

  it("shows both parts and a range with enough decimals to compare with zero", () => {
    render(<BacktestPage />);
    expect(screen.getByRole("table", { name: "Results after costs, 2014–2020" })).toBeTruthy();
    expect(screen.getByRole("table", { name: "Results after costs, 2021–2025" })).toBeTruthy();
    const ranges = screen.getByRole("table", { name: /95% range/ });
    expect(within(ranges).getByText("-0.0313% to -0.0073%")).toBeTruthy();
    expect(within(ranges).getByText("-0.0386% to -0.0082%")).toBeTruthy();
    expect(within(ranges).getByText("-0.0337% to +0.0059%")).toBeTruthy();
  });

  it("lists the limits and links to the full method", () => {
    render(<BacktestPage />);
    expect(screen.getByText("Only today's winners.")).toBeTruthy();
    expect(screen.getByText("No collapses to avoid.")).toBeTruthy();
    expect(screen.getByRole("link", { name: /full method/ }).getAttribute("href")).toMatch(/docs\/backtesting\.md$/);
  });
});

describe("backtest notice", () => {
  it("is on the signals page", () => {
    render(<SignalsPage {...props} />);
    expectNotice();
  });

  it("is on the daily brief, signed in or not", async () => {
    mockApi({ "POST /api/v1/auth/refresh": json({ detail: "no session" }, 401) });
    renderWithAuth(<BriefPage {...props} />);
    expectNotice();
    expect(await screen.findByText("Sign in to see your daily brief")).toBeTruthy();
    expectNotice();
  });
});
