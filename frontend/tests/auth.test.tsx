import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AuthForm, safeNext } from "@/components/auth/AuthForm";
import { RequireAuth } from "@/components/auth/RequireAuth";
import { refreshSession, useAuth } from "@/lib/auth";
import { SESSION, authHeader, json, mockApi, renderWithAuth } from "./helpers";

const push = vi.fn();
const replace = vi.fn();
// The real router object is stable between renders.
const router = { push, replace, refresh: vi.fn() };
const search = vi.hoisted(() => ({ value: "" }));
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/portfolio",
  useSearchParams: () => new URLSearchParams(search.value),
}));

beforeEach(() => {
  search.value = "next=/watchlists";
  replace.mockClear();
  localStorage.clear();
  document.documentElement.removeAttribute("data-signed-in");
});

function Probe() {
  const { status, user, authRequest } = useAuth();
  return (
    <div>
      <p data-testid="status">{status}</p>
      <p>{user?.display_name}</p>
      <button type="button" onClick={() => void authRequest("/api/v1/watchlists")}>
        load
      </button>
    </div>
  );
}

describe("AuthProvider", () => {
  it("restores the session from the refresh cookie on load", async () => {
    const { calls } = mockApi({ "POST /api/v1/auth/refresh": json(SESSION) });
    renderWithAuth(<Probe />);
    expect(screen.getByTestId("status").textContent).toBe("loading");
    await waitFor(() => expect(screen.getByTestId("status").textContent).toBe("authenticated"));
    expect(screen.getByText("Alice")).toBeTruthy();
    expect(calls[0].init?.credentials).toBe("include"); // the httpOnly cookie must be sent
  });

  it("is anonymous when there's no valid refresh cookie", async () => {
    mockApi({ "POST /api/v1/auth/refresh": json({ detail: "Please sign in", code: "not_authenticated" }, 401) });
    renderWithAuth(<Probe />);
    await waitFor(() => expect(screen.getByTestId("status").textContent).toBe("anonymous"));
  });

  it("refreshes an expired access token once and retries the request", async () => {
    let refreshes = 0;
    let watchlistCalls = 0;
    const { calls } = mockApi({
      "POST /api/v1/auth/refresh": () => {
        refreshes += 1;
        return json({ ...SESSION, access_token: `access-${refreshes}` });
      },
      "GET /api/v1/watchlists": (init) => {
        watchlistCalls += 1;
        return authHeader(init) === "Bearer access-2"
          ? json([])
          : json({ detail: "Your session has expired.", code: "token_expired" }, 401);
      },
    });
    renderWithAuth(<Probe />);
    await waitFor(() => expect(screen.getByTestId("status").textContent).toBe("authenticated"));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "load" }));
    });
    await waitFor(() => expect(watchlistCalls).toBe(2));
    expect(refreshes).toBe(2);
    expect(authHeader(calls.at(-1)?.init)).toBe("Bearer access-2");
  });

  it("shares one refresh between concurrent callers", async () => {
    const { fetchMock } = mockApi({ "POST /api/v1/auth/refresh": json(SESSION) });
    const [a, b] = await Promise.all([refreshSession(), refreshSession()]);
    expect(a).toEqual(b);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("retries once when another tab won a refresh race", async () => {
    let attempts = 0;
    mockApi({
      "POST /api/v1/auth/refresh": () => {
        attempts += 1;
        return attempts === 1 ? json({ detail: "retry", code: "refresh_race" }, 401) : json(SESSION);
      },
    });
    await expect(refreshSession()).resolves.toEqual(SESSION);
    expect(attempts).toBe(2);
  });
});

describe("AuthForm", () => {
  it("shows the server's message when sign-in fails", async () => {
    mockApi({
      "POST /api/v1/auth/refresh": json({ code: "not_authenticated" }, 401),
      "POST /api/v1/auth/login": json({ detail: "Incorrect email or password.", code: "invalid_credentials" }, 401),
    });
    renderWithAuth(<AuthForm mode="login" />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "alice@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "nope-nope" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Incorrect email or password.");
    expect(replace).not.toHaveBeenCalled();
  });

  it("registers with the browser's timezone and goes to ?next=", async () => {
    const { calls } = mockApi({
      "POST /api/v1/auth/refresh": json({ code: "not_authenticated" }, 401),
      "POST /api/v1/auth/register": json(SESSION, 201),
    });
    renderWithAuth(<AuthForm mode="register" />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "alice@example.com" } });
    fireEvent.change(screen.getByLabelText(/^Password/), { target: { value: "long-enough-1" } });
    fireEvent.change(screen.getByLabelText(/Date of birth/), { target: { value: "1990-05-17" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/watchlists"));
    const body = JSON.parse(String(calls.find((c) => c.path === "/api/v1/auth/register")?.init?.body));
    expect(body.timezone).toBe(Intl.DateTimeFormat().resolvedOptions().timeZone);
    expect(body.birth_date).toBe("1990-05-17");
  });

  describe("age gate", () => {
    const fill = (birthDate: string) => {
      fireEvent.change(screen.getByLabelText("Email"), { target: { value: "kid@example.com" } });
      fireEvent.change(screen.getByLabelText(/^Password/), { target: { value: "long-enough-1" } });
      if (birthDate) fireEvent.change(screen.getByLabelText(/Date of birth/), { target: { value: birthDate } });
      fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    };
    const yearsAgo = (years: number) => {
      const d = new Date();
      return `${d.getFullYear() - years}-01-01`;
    };

    it("asks for a date of birth before creating an account", async () => {
      localStorage.clear();
      const { calls } = mockApi({ "POST /api/v1/auth/refresh": json({ code: "not_authenticated" }, 401) });
      renderWithAuth(<AuthForm mode="register" />);
      fill("");
      expect((await screen.findByRole("alert")).textContent).toBe("Please enter your date of birth.");
      expect(calls.some((c) => c.path === "/api/v1/auth/register")).toBe(false);
    });

    it("refuses an under-age visitor without sending anything, and keeps refusing after a reload", async () => {
      localStorage.clear();
      const { calls } = mockApi({ "POST /api/v1/auth/refresh": json({ code: "not_authenticated" }, 401) });
      const first = renderWithAuth(<AuthForm mode="register" />);
      fill(yearsAgo(10));
      expect(await screen.findByText("We can't create an account for you.")).toBeTruthy();
      // Their email and password never left the browser.
      expect(calls.some((c) => c.path === "/api/v1/auth/register")).toBe(false);

      first.unmount();
      renderWithAuth(<AuthForm mode="register" />);
      expect(await screen.findByText("We can't create an account for you.")).toBeTruthy();
      expect(screen.queryByLabelText(/Date of birth/)).toBeNull();
      localStorage.clear();
    });

    it("honours the server's refusal too", async () => {
      localStorage.clear();
      mockApi({
        "POST /api/v1/auth/refresh": json({ code: "not_authenticated" }, 401),
        "POST /api/v1/auth/register": json({ detail: "You must be at least 13 years old.", code: "age_restricted" }, 403),
      });
      renderWithAuth(<AuthForm mode="register" />);
      fill("1990-05-17");
      expect(await screen.findByText("We can't create an account for you.")).toBeTruthy();
      expect(push).not.toHaveBeenCalledWith("/watchlists");
      localStorage.clear();
    });

    it("doesn't apply to signing in", () => {
      mockApi({ "POST /api/v1/auth/refresh": json({ code: "not_authenticated" }, 401) });
      renderWithAuth(<AuthForm mode="login" />);
      expect(screen.queryByLabelText(/Date of birth/)).toBeNull();
    });
  });

  it("only follows same-site relative next paths", () => {
    expect(safeNext("/watchlists")).toBe("/watchlists");
    expect(safeNext("//evil.example")).toBe("/markets");
    expect(safeNext("https://evil.example")).toBe("/markets");
    expect(safeNext(null)).toBe("/markets");
  });

  it("keeps a new sign-in when the page's first session check answers late", async () => {
    let answer: (response: Response) => void = () => {};
    mockApi({
      "POST /api/v1/auth/refresh": () => new Promise<Response>((resolve) => (answer = resolve)),
      "POST /api/v1/auth/login": json(SESSION),
    });
    renderWithAuth(
      <>
        <Probe />
        <AuthForm mode="login" />
      </>,
    );
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "alice@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "long-enough-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(screen.getByTestId("status").textContent).toBe("authenticated"));
    await act(async () => answer(json({ code: "not_authenticated" }, 401)));
    expect(screen.getByTestId("status").textContent).toBe("authenticated");
    expect(replace).toHaveBeenCalledWith("/watchlists");
  });

  describe("when already signed in", () => {
    it.each(["login", "register"] as const)("leaves the %s page for ?next=", async (mode) => {
      mockApi({ "POST /api/v1/auth/refresh": json(SESSION) });
      renderWithAuth(<AuthForm mode={mode} />);
      await waitFor(() => expect(replace).toHaveBeenCalledWith("/watchlists"));
      expect(screen.queryByLabelText("Email")).toBeNull();
      expect(screen.getByRole("link", { name: "Continue" }).getAttribute("href")).toBe("/watchlists");
    });

    it("goes to the markets page without ?next=", async () => {
      search.value = "";
      mockApi({ "POST /api/v1/auth/refresh": json(SESSION) });
      renderWithAuth(<AuthForm mode="login" />);
      await waitFor(() => expect(replace).toHaveBeenCalledWith("/markets"));
    });

    it("applies the same checks to ?next=", async () => {
      search.value = `next=${encodeURIComponent("https://evil.example")}`;
      mockApi({ "POST /api/v1/auth/refresh": json(SESSION) });
      renderWithAuth(<AuthForm mode="login" />);
      await waitFor(() => expect(replace).toHaveBeenCalledWith("/markets"));
      expect(replace).toHaveBeenCalledTimes(1);
    });
  });

  describe("?next= destinations", () => {
    /** What the form sees: the browser has already decoded the query string once. */
    const fromQuery = (encoded: string) => safeNext(new URLSearchParams(`next=${encoded}`).get("next"));

    const OFF_SITE: [string, string][] = [
      ["two slashes", "//evil.example"],
      ["a slash and a backslash", "/\\evil.example"],
      ["two backslashes", "\\\\evil.example"],
      ["a tab between the slashes", "/\t/evil.example"],
      ["a newline between the slashes", "/\n/evil.example"],
      ["a carriage return between the slashes", "/\r/evil.example"],
      ["a tab before a backslash", "/\t\\evil.example"],
      ["dot segments before two slashes", "/..//evil.example"],
      ["an absolute https link", "https://evil.example"],
      ["an absolute link in capitals", "HTTPS://evil.example/portfolio"],
      ["a javascript: link", "javascript:alert(1)"],
      ["a javascript: link with a leading space", " javascript:alert(1)"],
      ["a javascript: link split by a tab", "java\tscript:alert(1)"],
      ["a data: link", "data:text/html,hi"],
      ["our own host as a prefix", "//localhost:3000.evil.example"],
    ];

    it.each(OFF_SITE)("refuses %s", (_name, raw) => {
      expect(safeNext(raw)).toBe("/markets");
      expect(fromQuery(encodeURIComponent(raw))).toBe("/markets");
      expect(fromQuery(encodeURIComponent(encodeURIComponent(raw)))).toBe("/markets");
    });

    it.each(["/%2Fevil.example", "/%2f%2fevil.example", "/%5Cevil.example", "/%09/evil.example", "/%0A/evil.example"])(
      "refuses the encoded form %s",
      (raw) => {
        expect(safeNext(raw)).toBe("/markets");
        expect(fromQuery(raw)).toBe("/markets");
      },
    );

    it.each([
      "/login",
      "/login?next=/brief",
      "/login/",
      "/LOGIN",
      "/%6Cogin",
      "/brief/../login",
      "/register",
      "/register#top",
      "/api",
      "/api/v1/auth/logout",
    ])("refuses %s, which isn't a page to land on", (raw) => {
      expect(safeNext(raw)).toBe("/markets");
    });

    it.each(["", "watchlists", "?tab=news", "/100%", "/%E0%A4%A"])("falls back for %j", (raw) => {
      expect(safeNext(raw)).toBe("/markets");
    });

    it.each([
      "/",
      "/calendar",
      "/compare?symbols=AAPL,MSFT&range=1y",
      "/search?q=a%26b%20c",
      "/stock/AAPL?tab=news#latest",
      "/stock/OANDA%3AEUR_USD",
      "/search?q=https://example.com//x",
      "/loginhelp",
      "/apiary",
    ])("keeps %s unchanged", (raw) => {
      expect(safeNext(raw)).toBe(raw);
      expect(fromQuery(encodeURIComponent(raw))).toBe(raw);
    });

    const signIn = async () => {
      mockApi({
        "POST /api/v1/auth/refresh": json({ code: "not_authenticated" }, 401),
        "POST /api/v1/auth/login": json(SESSION),
      });
      renderWithAuth(<AuthForm mode="login" />);
      fireEvent.change(screen.getByLabelText("Email"), { target: { value: "alice@example.com" } });
      fireEvent.change(screen.getByLabelText("Password"), { target: { value: "long-enough-1" } });
      fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
      await waitFor(() => expect(replace).toHaveBeenCalledTimes(1));
    };

    it.each(OFF_SITE)("signing in with %s goes to the default page", async (_name, raw) => {
      search.value = `next=${encodeURIComponent(raw)}`;
      await signIn();
      expect(replace).toHaveBeenCalledWith("/markets");
    });

    it("signing in keeps a normal path with its query string", async () => {
      search.value = `next=${encodeURIComponent("/compare?symbols=AAPL,MSFT")}`;
      await signIn();
      expect(replace).toHaveBeenCalledWith("/compare?symbols=AAPL,MSFT");
    });

    it.each([
      ["login", "Create an account", "/register"],
      ["register", "Sign in", "/login"],
    ] as const)("the link from the %s page carries only a safe next", (mode, name, target) => {
      const href = (query: string) => {
        search.value = query;
        mockApi({ "POST /api/v1/auth/refresh": json({ code: "not_authenticated" }, 401) });
        const view = renderWithAuth(<AuthForm mode={mode} />);
        const value = screen.getByRole("link", { name }).getAttribute("href");
        view.unmount();
        return value;
      };
      for (const [, raw] of OFF_SITE) {
        expect(href(`next=${encodeURIComponent(raw)}`)).toBe(`${target}?next=%2Fmarkets`);
      }
      const path = "/compare?symbols=AAPL,MSFT";
      expect(href(`next=${encodeURIComponent(path)}`)).toBe(`${target}?next=${encodeURIComponent(path)}`);
      expect(href("")).toBe(target);
    });
  });
});

describe("RequireAuth", () => {
  it("prompts anonymous visitors to sign in instead of rendering the page", async () => {
    mockApi({ "POST /api/v1/auth/refresh": json({ code: "not_authenticated" }, 401) });
    renderWithAuth(
      <RequireAuth what="portfolio">
        <p>secret</p>
      </RequireAuth>,
    );
    expect(await screen.findByText("Sign in to see your portfolio")).toBeTruthy();
    expect(screen.queryByText("secret")).toBeNull();
    expect(screen.getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe("/login?next=%2Fportfolio");
  });
});

it("useAuth fails loudly outside <AuthProvider>", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  expect(() => render(<Probe />)).toThrow(/AuthProvider/);
});
