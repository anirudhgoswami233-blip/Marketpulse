import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AccountView } from "@/components/account/AccountView";
import { AuthNav } from "@/components/auth/AuthNav";
import { RequireAuth } from "@/components/auth/RequireAuth";
import { AuthProvider, useAuth } from "@/lib/auth";
import { SIGNED_IN_STORAGE_KEY } from "@/lib/signedIn";
import { SESSION, authHeader, json, mockApi } from "./helpers";

const router = { push: vi.fn(), replace: vi.fn(), refresh: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/account" }));

const ENDED = () => json({ detail: "Your session has ended.", code: "invalid_refresh" }, 401);
type Routes = Parameters<typeof mockApi>[0];

beforeEach(() => {
  router.push.mockClear();
  localStorage.clear();
  document.documentElement.removeAttribute("data-signed-in");
});

function Load() {
  const { authRequest } = useAuth();
  return (
    <button type="button" onClick={() => void authRequest("/api/v1/watchlists").catch(() => {})}>
      load
    </button>
  );
}

async function open(routes: Routes = {}) {
  const api = mockApi({ "POST /api/v1/auth/refresh": json(SESSION), ...routes });
  render(
    <AuthProvider>
      <AuthNav />
      <Load />
      <RequireAuth what="account settings">
        <AccountView />
      </RequireAuth>
    </AuthProvider>,
  );
  await screen.findByLabelText("Current password");
  return api;
}

const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const sentTo = (calls: { path: string; init?: RequestInit }[], path: string) => calls.filter((c) => c.path === path);
const fillPasswords = (current: string, next: string, repeat = next) => {
  type("Current password", current);
  type("New password", next);
  type("Repeat new password", repeat);
};

describe("change password", () => {
  it("keeps this device signed in with the new session, without a reload", async () => {
    const { calls } = await open({
      "POST /api/v1/auth/password": json({ ...SESSION, access_token: "access-2" }),
      "GET /api/v1/watchlists": json([]),
    });
    fillPasswords("old-password", "new-password");
    press("Change password");
    expect((await screen.findByRole("status")).textContent).toMatch(/Password changed/);
    const [change] = sentTo(calls, "/api/v1/auth/password");
    expect(change.init?.credentials).toBe("include"); // or the browser would drop the new cookies
    expect(JSON.parse(String(change.init?.body))).toEqual({ current_password: "old-password", new_password: "new-password" });
    expect((screen.getByLabelText("Current password") as HTMLInputElement).value).toBe("");

    press("load");
    await waitFor(() => expect(sentTo(calls, "/api/v1/watchlists")).toHaveLength(1));
    expect(authHeader(sentTo(calls, "/api/v1/watchlists")[0].init)).toBe("Bearer access-2");
    expect(sentTo(calls, "/api/v1/auth/refresh")).toHaveLength(1);
  });

  it.each([
    ["", "new-password", "new-password", /current password/],
    ["old-password", "short", "short", /at least 8/],
    ["same-password", "same-password", "same-password", /different/],
    ["old-password", "new-password", "new-passwrod", /don't match/],
  ])("explains a problem before sending anything (%#)", async (current, next, repeat, message) => {
    const { calls } = await open();
    fillPasswords(current, next, repeat);
    press("Change password");
    expect((await screen.findByRole("alert")).textContent).toMatch(message);
    expect(sentTo(calls, "/api/v1/auth/password")).toHaveLength(0);
  });

  it("sends a wrong password only once and stays signed in", async () => {
    const { calls } = await open({
      "POST /api/v1/auth/password": json({ detail: "That password isn't correct.", code: "wrong_password" }, 403),
    });
    fillPasswords("wrong-password", "new-password");
    press("Change password");
    expect((await screen.findByRole("alert")).textContent).toBe("That password isn't correct.");
    expect(sentTo(calls, "/api/v1/auth/password")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Sign out" })).toBeTruthy();
  });

  it("labels its fields for password managers", async () => {
    await open();
    const value = (label: string) => screen.getByLabelText(label).getAttribute("autocomplete");
    expect(value("Current password")).toBe("current-password");
    expect(value("New password")).toBe("new-password");
    expect(value("Repeat new password")).toBe("new-password");
    expect(value("Your password")).toBe("current-password");
    const names = document.querySelectorAll<HTMLInputElement>('input[autocomplete="username"]');
    expect([...names].map((input) => input.value)).toEqual([SESSION.user.email, SESSION.user.email]);
  });
});

describe("ending sessions", () => {
  it("signs out everywhere, clears the browser's note and leaves the page", async () => {
    const { calls } = await open({ "POST /api/v1/auth/sign-out-everywhere": json(null, 204) });
    expect(localStorage.getItem(SIGNED_IN_STORAGE_KEY)).toBe("1");
    press("Sign out everywhere");
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/"));
    expect(localStorage.getItem(SIGNED_IN_STORAGE_KEY)).toBeNull();
    expect(document.documentElement.hasAttribute("data-signed-in")).toBe(false);
    expect(sentTo(calls, "/api/v1/auth/sign-out-everywhere")[0].init?.credentials).toBe("include");
    expect(screen.getByText("Sign in to see your account settings")).toBeTruthy();
  });

  it("stays signed in and says so when the server can't be reached", async () => {
    await open({ "POST /api/v1/auth/sign-out-everywhere": () => Promise.reject(new TypeError("offline")) });
    press("Sign out everywhere");
    expect((await screen.findByRole("alert")).textContent).toMatch(/couldn't reach/);
    expect(router.push).not.toHaveBeenCalled();
    expect(localStorage.getItem(SIGNED_IN_STORAGE_KEY)).toBe("1");
  });

  it("another tab shows the signed-out state, not an error, on its next request", async () => {
    let refreshes = 0;
    await open({
      "POST /api/v1/auth/refresh": () => (++refreshes === 1 ? json(SESSION) : ENDED()),
      "GET /api/v1/watchlists": json({ detail: "Please sign in", code: "not_authenticated" }, 401),
    });
    await act(async () => press("load"));
    expect(await screen.findByText("Sign in to see your account settings")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
    expect(localStorage.getItem(SIGNED_IN_STORAGE_KEY)).toBeNull();
  });
});

describe("download my data", () => {
  it("saves a JSON file", async () => {
    let saved: Blob | undefined;
    vi.stubGlobal(
      "URL",
      Object.assign(URL, {
        createObjectURL: (blob: Blob) => {
          saved = blob;
          return "blob:test";
        },
        revokeObjectURL: () => {},
      }),
    );
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const { calls } = await open({ "GET /api/v1/auth/export": json({ profile: { email: "alice@example.com" } }) });
    press("Download my data");
    expect((await screen.findByRole("status")).textContent).toMatch(/download has started/);
    expect(click).toHaveBeenCalledTimes(1);
    expect((click.mock.instances[0] as unknown as HTMLAnchorElement).download).toBe("marketpulse-data.json");
    expect(saved?.type).toBe("application/json");
    expect(sentTo(calls, "/api/v1/auth/export")[0].init?.cache).toBe("no-store");
  });
});

describe("delete my account", () => {
  const card = () => screen.getByRole("heading", { name: "Delete my account" }).closest("section") as HTMLElement;

  it("says it's permanent and needs the password and the typed word", async () => {
    const { calls } = await open();
    expect(within(card()).getByText(/This is permanent/)).toBeTruthy();
    press("Delete my account");
    expect((await screen.findByRole("alert")).textContent).toMatch(/Enter your password/);
    type("Your password", "old-password");
    type("Type DELETE to confirm", "delete");
    press("Delete my account");
    expect((await screen.findByRole("alert")).textContent).toMatch(/Type DELETE in capitals/);
    expect(sentTo(calls, "/api/v1/auth/delete-account")).toHaveLength(0);
  });

  it("deletes the account, clears the browser's note and leaves the page", async () => {
    const { calls } = await open({ "POST /api/v1/auth/delete-account": json(null, 204) });
    type("Your password", "old-password");
    type("Type DELETE to confirm", "DELETE");
    press("Delete my account");
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/"));
    const [request] = sentTo(calls, "/api/v1/auth/delete-account");
    expect(JSON.parse(String(request.init?.body))).toEqual({ password: "old-password", confirmation: "DELETE" });
    expect(request.init?.credentials).toBe("include");
    expect(localStorage.getItem(SIGNED_IN_STORAGE_KEY)).toBeNull();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });
});

it("the header links to the account page", async () => {
  await open();
  expect(screen.getByRole("link", { name: "Account settings for Alice" }).getAttribute("href")).toBe("/account");
});
