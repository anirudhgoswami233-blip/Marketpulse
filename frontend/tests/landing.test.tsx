import { readFileSync, statSync } from "node:fs";
import path from "node:path";

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import LandingPage, { metadata } from "@/app/page";
import { AuthNav } from "@/components/auth/AuthNav";
import { Logo } from "@/components/layout/Logo";
import { useAuth } from "@/lib/auth";
import { SIGNED_IN_STORAGE_KEY, signedInInitScript } from "@/lib/signedIn";
import { SESSION, json, mockApi, renderWithAuth } from "./helpers";

const nav = vi.hoisted(() => ({ pathname: "/", push: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: nav.push, refresh: vi.fn() }),
  usePathname: () => nav.pathname,
}));

const root = document.documentElement;
const shownSignedIn = () => root.hasAttribute("data-signed-in");
const note = () => localStorage.getItem(SIGNED_IN_STORAGE_KEY);
const runInitScript = () => new Function(signedInInitScript)();

beforeEach(() => {
  nav.pathname = "/";
  nav.push.mockClear();
  localStorage.clear();
  root.removeAttribute("data-signed-in");
});

describe("landing page", () => {
  it("has the sections in order", () => {
    render(<LandingPage />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Follow global markets and see why a signal fired.");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Markets",
      "Stock pages with explained signals",
      "Paper trading with risk metrics",
      "Daily brief",
      "We tested our own signals. They failed.",
      "How it's built",
    ]);
    expect(screen.getByRole("img", { name: /markets page/ })).toBeTruthy();
  });

  it("states the backtest result from the saved file", () => {
    render(<LandingPage />);
    expect(
      screen.getByText(
        "Total return 2014-2025, after costs: our signals 164.4%. Holding the same stocks, with the same average share in cash: 360.2%.",
      ),
    ).toBeTruthy();
    expect(screen.getByRole("link", { name: "See the full result" }).getAttribute("href")).toBe("/backtest");
  });

  it("doesn't call the prices live", () => {
    const { container } = render(<LandingPage />);
    expect(container.textContent).toContain("US prices");
    expect(`${container.textContent} ${metadata.description}`).not.toMatch(/\blive\b/i);
  });

  it("offers the markets and an account, or the dashboard to signed-in visitors", () => {
    const { container } = render(<LandingPage />);
    const links = (selector: string) =>
      within(container.querySelector<HTMLElement>(selector)!)
        .getAllByRole("link")
        .map((a) => [a.textContent, a.getAttribute("href")]);
    expect(links(".when-signed-out")).toEqual([
      ["Explore the markets", "/markets"],
      ["Create an account", "/register"],
    ]);
    expect(links(".when-signed-in")).toEqual([["Open dashboard", "/markets"]]);
  });

  it("links to the code and the portfolio", () => {
    render(<LandingPage />);
    expect(screen.getByRole("link", { name: "Code on GitHub" }).getAttribute("href")).toBe(
      "https://github.com/anirudhgoswami233-blip/Marketpulse",
    );
    expect(screen.getByRole("link", { name: "My portfolio" }).getAttribute("href")).toBe(
      "https://anirudhgoswami233-blip.github.io/Portfolio/",
    );
  });

  it("keeps the screenshots and the preview image small", () => {
    const size = (file: string) => statSync(path.resolve(__dirname, "..", file)).size;
    for (const name of ["desktop-light", "desktop-dark", "phone-light", "phone-dark"]) {
      expect(size(`components/landing/markets-${name}.webp`)).toBeLessThan(200_000);
    }
    expect(size("app/opengraph-image.png")).toBeLessThan(500_000);
  });
});

describe("the 'was signed in' note", () => {
  function SignOut() {
    const { status, logout, authRequest } = useAuth();
    return (
      <>
        <p>{status}</p>
        <button onClick={() => void logout().catch(() => {})}>out</button>
        <button onClick={() => void authRequest("/api/v1/watchlists").catch(() => {})}>load</button>
      </>
    );
  }
  const signedOutAnswer = json({ code: "not_authenticated" }, 401);

  it("is saved with the session and holds nothing about the user", async () => {
    mockApi({ "POST /api/v1/auth/refresh": json(SESSION) });
    renderWithAuth(<SignOut />);
    await screen.findByText("authenticated");
    expect(note()).toBe("1");
    expect(localStorage.length).toBe(1);
    expect(shownSignedIn()).toBe(true);
  });

  it.each([
    ["succeeds", new Response(null, { status: 204 })],
    ["fails", json({ detail: "error" }, 500)],
  ])("is cleared on sign-out when the request %s", async (_name, answer) => {
    mockApi({ "POST /api/v1/auth/refresh": json(SESSION), "POST /api/v1/auth/logout": answer });
    renderWithAuth(<SignOut />);
    await screen.findByText("authenticated");
    fireEvent.click(screen.getByRole("button", { name: "out" }));
    await screen.findByText("anonymous");
    await waitFor(() => expect(note()).toBeNull());
    expect(shownSignedIn()).toBe(false);
  });

  it("is cleared when the session has expired by the next visit", async () => {
    localStorage.setItem(SIGNED_IN_STORAGE_KEY, "1");
    runInitScript();
    expect(shownSignedIn()).toBe(true);
    mockApi({ "POST /api/v1/auth/refresh": signedOutAnswer });
    renderWithAuth(<SignOut />);
    await screen.findByText("anonymous");
    expect(note()).toBeNull();
    expect(shownSignedIn()).toBe(false);
  });

  it("is cleared when the session expires while the page is open", async () => {
    let refreshes = 0;
    mockApi({
      "POST /api/v1/auth/refresh": () => (refreshes++ === 0 ? json(SESSION) : signedOutAnswer.clone()),
      "GET /api/v1/watchlists": json({ code: "token_expired" }, 401),
    });
    renderWithAuth(<SignOut />);
    await screen.findByText("authenticated");
    fireEvent.click(screen.getByRole("button", { name: "load" }));
    await screen.findByText("anonymous");
    expect(note()).toBeNull();
    expect(shownSignedIn()).toBe(false);
  });

  it("survives an outage, which says nothing about the session", async () => {
    localStorage.setItem(SIGNED_IN_STORAGE_KEY, "1");
    runInitScript();
    mockApi({ "POST /api/v1/auth/refresh": json({ detail: "unavailable" }, 503) });
    renderWithAuth(<SignOut />);
    await screen.findByText("anonymous");
    expect(note()).toBe("1");
    expect(shownSignedIn()).toBe(false); // in line with the rest of the page
  });

  it("does nothing, without errors, when storage is blocked", async () => {
    vi.stubGlobal("localStorage", undefined);
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      get: () => {
        throw new DOMException("blocked", "SecurityError");
      },
    });
    const errors = vi.spyOn(console, "error");
    expect(runInitScript).not.toThrow();
    expect(shownSignedIn()).toBe(false);
    mockApi({
      "POST /api/v1/auth/refresh": json(SESSION),
      "POST /api/v1/auth/logout": new Response(null, { status: 204 }),
    });
    renderWithAuth(<SignOut />);
    await screen.findByText("authenticated");
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "out" })));
    await screen.findByText("anonymous");
    expect(shownSignedIn()).toBe(false);
    expect(errors).not.toHaveBeenCalled();
  });
});

describe("header", () => {
  it("sends the logo to the landing page, or to the markets when signed in", () => {
    const { container } = render(<Logo />);
    expect(container.querySelector(".when-signed-out")!.getAttribute("href")).toBe("/");
    expect(container.querySelector(".when-signed-in")!.getAttribute("href")).toBe("/markets");
  });

  it("offers sign-in while the session is still loading", async () => {
    let answer: (response: Response) => void = () => {};
    mockApi({ "POST /api/v1/auth/refresh": () => new Promise<Response>((resolve) => (answer = resolve)) });
    renderWithAuth(<AuthNav />);
    const link = screen.getByRole("link", { name: "Sign in" });
    expect(link.className).toContain("when-signed-out");
    expect(link.getAttribute("href")).toBe("/login"); // not back to the landing page
    await act(async () => answer(json({ code: "not_authenticated" }, 401))); // the page shares one refresh at a time
  });

  it("returns to the landing page after signing out", async () => {
    nav.pathname = "/portfolio";
    mockApi({
      "POST /api/v1/auth/refresh": json(SESSION),
      "POST /api/v1/auth/logout": new Response(null, { status: 204 }),
    });
    renderWithAuth(<AuthNav />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/"));
    expect((await screen.findByRole("link", { name: "Sign in" })).getAttribute("href")).toBe("/login?next=%2Fportfolio");
  });

  it("has styles that hide the version that doesn't apply", () => {
    const css = readFileSync(path.resolve(__dirname, "../app/globals.css"), "utf8");
    expect(css).toMatch(/:root:not\(\[data-signed-in\]\) \.when-signed-in/);
    expect(css).toMatch(/:root\[data-signed-in\] \.when-signed-out/);
  });
});
