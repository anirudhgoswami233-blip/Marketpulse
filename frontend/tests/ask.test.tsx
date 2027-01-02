import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AskPanel } from "@/components/ask/AskPanel";
import type { AskAnswer, AskStatus } from "@/types/api";

import { SESSION, json, mockApi, renderWithAuth } from "./helpers";

vi.mock("next/navigation", () => ({
  usePathname: () => "/ask",
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
}));

const DISCLAIMER = "Educational information based on technical indicators, not financial advice.";
const OFF: AskStatus = { provider: null, topics: [], remaining: null, daily_limit: null, disclaimer: DISCLAIMER };
const ON: AskStatus = { ...OFF, provider: "Groq", topics: ["backtest"], remaining: 5, daily_limit: 5 };
const AAPL = { symbol: "AAPL", display_symbol: "AAPL", description: "APPLE INC", exchange: "US" };
const FACTS: AskAnswer = {
  outcome: "facts",
  note: null,
  stock: AAPL,
  candidates: [],
  answer: [],
  written_by: null,
  facts: [
    { number: 1, topic: "price", text: "Last price: $227.46", source: "Finnhub", as_of: "2026-10-19T15:00:00Z", stale: false },
  ],
  missing: [],
  remaining: null,
  disclaimer: DISCLAIMER,
};

function setup(status: AskStatus, answer: AskAnswer | Response, stock?: typeof AAPL) {
  const api = mockApi({
    "POST /api/v1/auth/refresh": json(SESSION),
    "GET /api/v1/ask": json(status),
    "POST /api/v1/ask": answer instanceof Response ? answer : json(answer),
  });
  return { ...api, view: renderWithAuth(<AskPanel stock={stock} />) };
}

async function ask(question: string) {
  fireEvent.change(await screen.findByLabelText("Your question"), { target: { value: question } });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
}

beforeEach(() => vi.unstubAllGlobals());

describe("AskPanel", () => {
  it("asks signed-out visitors to sign in and sends nothing", async () => {
    const { calls } = mockApi({ "POST /api/v1/auth/refresh": json({ detail: "no", code: "unauthorized" }, 401) });
    renderWithAuth(<AskPanel />);
    expect(await screen.findByText("Sign in to ask a question")).toBeTruthy();
    expect(calls.every((c) => !c.path.startsWith("/api/v1/ask"))).toBe(true);
  });

  it("dates the backtest without inventing a time of day", async () => {
    const fact = { ...FACTS.facts[0], topic: "backtest", source: "MarketPulse backtest", as_of: "2026-12-31T00:00:00Z" };
    setup(OFF, { ...FACTS, stock: null, facts: [fact] });
    await ask("How did the backtest do?");
    expect(await screen.findByText("MarketPulse backtest · test run on Dec 31, 2026")).toBeTruthy();
  });

  it("shows facts with their source, time and disclaimer, and never mentions AI while it's off", async () => {
    const { calls, view } = setup(OFF, FACTS, AAPL);
    await ask("What is the price?");
    expect(await screen.findByText("Last price: $227.46")).toBeTruthy();
    expect(screen.getByText(/Finnhub · data as of/).querySelector("time")).toBeTruthy();
    expect(screen.getByText(DISCLAIMER)).toBeTruthy();
    expect(view.container.textContent).not.toMatch(/\bAI\b|Groq|Claude/);
    const sent = calls.find((c) => c.method === "POST" && c.path === "/api/v1/ask");
    expect(JSON.parse(String(sent?.init?.body))).toEqual({ question: "What is the price?", symbol: "AAPL", exchange: "US" });
  });

  it("says before asking which questions go to the provider", async () => {
    setup(ON, FACTS);
    expect(await screen.findByText(/Questions about our backtest go to Groq, an outside AI provider/)).toBeTruthy();
    expect(screen.getByText(/Don't include personal details/)).toBeTruthy();
    expect(screen.getByText(/AI answers left today: 5 of 5/)).toBeTruthy();
  });

  it("offers no question box until it knows where questions go", async () => {
    mockApi({
      "POST /api/v1/auth/refresh": json(SESSION),
      "GET /api/v1/ask": json({ detail: "Something went wrong.", code: "internal" }, 500),
    });
    renderWithAuth(<AskPanel />);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.queryByLabelText("Your question")).toBeNull();
  });

  it("shows AI text as plain text, with its citations and a label", async () => {
    const text = '<img src=x onerror="alert(1)"> [link](https://evil.example) https://evil.example';
    const { view } = setup(ON, {
      ...FACTS, outcome: "answered", written_by: "Groq", remaining: 4, answer: [{ text, facts: [1, 2] }],
    });
    await ask("How did the backtest go?");
    expect(await screen.findByText(/Written by an AI \(Groq\)/)).toBeTruthy();
    const answer = screen.getByRole("region", { name: "Answer" });
    expect(answer.textContent).toContain(text);
    expect(answer.textContent).toContain("[1] [2]");
    expect(view.container.querySelector("img")).toBeNull();
    expect(answer.querySelector("a")).toBeNull();
    expect(screen.getByText(/AI answers left today: 4 of 5/)).toBeTruthy();
  });

  it("lets the visitor pick from the stocks a question could mean, and asks again", async () => {
    const answers = [
      { ...FACTS, outcome: "choose_stock", note: "Which stock do you mean?", stock: null, facts: [], candidates: [AAPL] },
      FACTS,
    ];
    const { calls } = mockApi({
      "POST /api/v1/auth/refresh": json(SESSION),
      "GET /api/v1/ask": json(OFF),
      "POST /api/v1/ask": () => json(answers.shift()),
    });
    renderWithAuth(<AskPanel />);
    await ask("What is the price of App?");
    fireEvent.click(await screen.findByRole("button", { name: /APPLE INC/ }));
    expect(await screen.findByText("Last price: $227.46")).toBeTruthy();
    const bodies = calls.filter((c) => c.method === "POST" && c.path === "/api/v1/ask").map((c) => JSON.parse(String(c.init?.body)));
    expect(bodies.map((b) => b.symbol)).toEqual([null, "AAPL"]);
  });

  it("names missing data and shows notes", async () => {
    setup(OFF, { ...FACTS, outcome: "refused", note: "We don't give buy or sell advice, or predict prices.", missing: ["earnings"] }, AAPL);
    await ask("Should I buy?");
    expect(await screen.findByText(/We don't give buy or sell advice/)).toBeTruthy();
    expect(screen.getByText(/Not available for this stock right now: earnings/)).toBeTruthy();
  });

  it("shows an error the visitor can retry", async () => {
    setup(OFF, json({ detail: "You've asked a lot of questions.", code: "too_many_requests" }, 429), AAPL);
    await ask("What is the price?");
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("You've asked a lot of questions."));
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });
});
