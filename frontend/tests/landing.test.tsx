import { readFileSync, statSync } from "node:fs";
import path from "node:path";

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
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
// Next.js turns image imports into { src, width, height }; Vitest gives a plain path.
vi.mock("@/components/landing/markets-desktop-dark.webp", () => ({ default: { src: "/desktop.webp", width: 2400, height: 1500 } }));
vi.mock("@/components/landing/markets-phone-dark.webp", () => ({ default: { src: "/phone.webp", width: 780, height: 1400 } }));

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
  const links = (container: HTMLElement, selector: string) =>
    [...container.querySelectorAll<HTMLElement>(selector)].flatMap((group) =>
      (group.matches("a") ? [group] : within(group).getAllByRole("link")).map((a) => [a.textContent, a.getAttribute("href")]),
    );

  it("has the sections in order", () => {
    render(<LandingPage />);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Every signalshows its work.");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "No black boxes.",
      "The whole world, one page.",
      "We tested our own signals.They failed.",
      "Look around.No account needed.",
    ]);
    expect(screen.getByRole("img", { name: /markets page/ })).toBeTruthy();
  });

  it("takes the backtest figures and bar lengths from the saved file", () => {
    const { container } = render(<LandingPage />);
    const section = container.querySelector<HTMLElement>("#backtest")!;
    expect(within(section).getByText("164.4%")).toBeTruthy();
    expect(within(section).getByText("360.2%")).toBeTruthy();
    const shares = [...section.querySelectorAll<HTMLElement>(".lp-bar i")].map((bar) => Number(bar.style.getPropertyValue("--share")));
    expect(shares[0]).toBeCloseTo(1.6438619523 / 3.6015273328, 6);
    expect(shares[1]).toBe(1);
    expect(links(container, "#backtest .lp-more")).toEqual([["See the full result →", "/backtest"]]);
  });

  it("doesn't call the prices live", () => {
    const { container } = render(<LandingPage />);
    expect(container.textContent).toContain("US prices");
    expect(`${container.textContent} ${metadata.description}`).not.toMatch(/\blive\b/i);
  });

  it("has a signed-in and a signed-out version of the logo, header button and both button rows", () => {
    const { container } = render(<LandingPage />);
    expect(links(container, ".when-signed-out")).toEqual([
      ["MarketPulse.", "/"],
      ["Sign in", "/login"],
      ["Explore the markets", "/markets"],
      ["Create an account", "/register"],
      ["Explore the markets", "/markets"],
    ]);
    expect(links(container, ".when-signed-in")).toEqual([
      ["MarketPulse.", "/markets"],
      ["Dashboard", "/markets"],
      ["Open dashboard", "/markets"],
      ["Open dashboard", "/markets"],
    ]);
  });

  it("links to every feature, the code and the portfolio", () => {
    const { container } = render(<LandingPage />);
    expect(links(container, ".lp-more").map(([, href]) => href)).toEqual([
      "/screener",
      "/markets",
      "/portfolio",
      "/brief",
      "/backtest",
    ]);
    expect(screen.getByRole("link", { name: "Read the code" }).getAttribute("href")).toBe(
      "https://github.com/anirudhgoswami233-blip/Marketpulse",
    );
    expect(screen.getByRole("link", { name: "Anirudh Goswami" }).getAttribute("href")).toBe(
      "https://anirudhgoswami233-blip.github.io/Portfolio/",
    );
    for (const anchor of container.querySelectorAll("nav a")) {
      expect(container.querySelector(anchor.getAttribute("href")!)).toBeTruthy();
    }
  });

  it("shows the example signal with its date and the disclaimer, and asks the backend for nothing", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { container } = render(<LandingPage />);
    const card = container.querySelector<HTMLElement>("#signals .lp-card")!;
    expect(card.textContent).toContain("30 December 2026");
    expect(card.textContent).toContain("Educational information based on technical indicators, not financial advice.");
    expect(within(card).getAllByRole("listitem")).toHaveLength(6);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("arrives complete: nothing in the HTML is hidden or waiting for a script", () => {
    const html = renderToStaticMarkup(<LandingPage />);
    expect(html).not.toContain("lp-waiting");
    for (const text of ["$100,000", "12 years", "164.4%", "360.2%", "09:30–16:00"]) expect(html).toContain(text);
  });

  it("doesn't touch the visitor's saved theme", () => {
    localStorage.setItem("mp-theme", "light");
    root.setAttribute("data-theme", "light");
    render(<LandingPage />);
    expect(localStorage.getItem("mp-theme")).toBe("light");
    expect(root.getAttribute("data-theme")).toBe("light");
    root.removeAttribute("data-theme");
  });

  it("keeps the screenshots and the preview image small", () => {
    const size = (file: string) => statSync(path.resolve(__dirname, "..", file)).size;
    for (const name of ["desktop-dark", "phone-dark"]) {
      expect(size(`components/landing/markets-${name}.webp`)).toBeLessThan(200_000);
    }
    expect(size("app/opengraph-image.png")).toBeLessThan(500_000);
  });
});

describe("landing styles", () => {
  it("can't reach other pages: every selector starts from .landing", () => {
    const css = readFileSync(path.resolve(__dirname, "../components/landing/landing.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    const found: string[] = [];
    let depth = 0;
    let start = 0;
    for (let i = 0; i < css.length; i++) {
      if (css[i] === "{") {
        const selector = css.slice(start, i).trim();
        // At-rules only wrap other rules, so look inside them; keyframes are named lp-*.
        if (depth === 0 && !selector.startsWith("@media")) found.push(selector);
        if (depth > 0 || !selector.startsWith("@media")) depth++;
        start = i + 1;
      } else if (css[i] === "}") {
        if (depth > 0) depth--;
        start = i + 1;
      }
    }
    expect(found.length).toBeGreaterThan(3);
    for (const selector of found) expect(selector).toMatch(/^(\.landing|:root:has\(\.landing:not\(\[style\*="none"\]\)\)|@keyframes lp-[a-z]+)$/);
  });
});

describe("landing motion", () => {
  let reveal: (element: Element) => void;
  const setUp = (reduced: boolean) => {
    vi.stubGlobal(
      "IntersectionObserver",
      class {
        constructor(callback: IntersectionObserverCallback) {
          reveal = (target) => callback([{ isIntersecting: true, target } as IntersectionObserverEntry], this as never);
        }
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
    vi.stubGlobal("matchMedia", () => ({ matches: reduced, addEventListener() {}, removeEventListener() {} }));
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({ top: 5000, left: 0 } as DOMRect);
  };

  it("hides only what's below the screen, then reveals it and counts up to the real number", async () => {
    setUp(false);
    const { container } = render(<LandingPage />);
    expect(container.querySelector("h1")!.className).not.toContain("lp-waiting");
    const stats = container.querySelector(".lp-stats")!;
    expect(stats.className).toContain("lp-waiting");
    act(() => reveal(stats));
    expect(stats.className).not.toContain("lp-waiting");
    await waitFor(() => expect(stats.querySelector("b")!.textContent).toBe("$100,000"));
  });

  it("does nothing when the visitor asks for less motion", () => {
    setUp(true);
    const { container } = render(<LandingPage />);
    expect(container.querySelector(".lp-waiting")).toBeNull();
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
    const { container } = render(<Logo className="" />);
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
