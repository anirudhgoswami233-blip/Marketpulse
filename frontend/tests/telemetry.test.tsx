import type { ErrorEvent } from "@sentry/nextjs";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import RouteError from "@/app/(site)/error";
import { ErrorState } from "@/components/ui/status";
import { ApiError, apiGet, toApiError } from "@/lib/api";
import { toSettled } from "@/lib/cached";
import { redact, sanitizeEvent, sentryOptions } from "@/lib/telemetry";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
vi.mock("next/cache", () => ({ cacheLife: vi.fn() }));

const ID = "0123456789abcdef";

async function failWith(status: number, body: unknown): Promise<ApiError> {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "X-Request-ID": ID } })),
  );
  return toApiError(await apiGet("/api/v1/forex").catch((error: unknown) => error));
}

describe("request references", () => {
  it("offers the backend's request ID when the server failed", async () => {
    const error = await failWith(500, { detail: "Something went wrong on our side.", code: "internal_error" });
    expect(error.reference).toBe(ID);
    expect(error.text).toBe(`Something went wrong on our side. (Reference: ${ID})`);
  });

  it("offers none when nothing broke", async () => {
    for (const [status, code] of [[401, "invalid_credentials"], [404, "not_found"], [503, "unavailable"]] as const) {
      const error = await failWith(status, { detail: "Expected.", code });
      expect(error.reference).toBeUndefined();
      expect(error.text).toBe("Expected.");
    }
  });

  it("keeps the ID of an error that comes from the page cache", () => {
    const failed = { message: "Down", status: 502, code: "provider_error", requestId: ID };
    expect(toSettled({ ok: false, error: failed }).error?.reference).toBe(ID);
  });

  it("shows the reference on error screens", () => {
    render(<ErrorState message="Broken" reference={ID} />);
    expect(screen.getByRole("alert")).toHaveProperty("textContent", expect.stringContaining(`Reference: ${ID}`));
  });

  it("shows a crashed page's digest, and nothing nobody could look up", () => {
    const { rerender } = render(<RouteError error={Object.assign(new Error("x"), { digest: "998877" })} retry={vi.fn()} />);
    expect(screen.getByText("998877")).toBeTruthy();
    rerender(<RouteError error={new Error("in the browser, without Sentry")} retry={vi.fn()} />);
    expect(screen.queryByText(/Reference/)).toBeNull();
  });
});

describe("what Sentry receives", () => {
  it("rebuilds events from allowed fields only", () => {
    const event = {
      type: undefined,
      event_id: "e1",
      message: "failed for alice@example.com",
      user: { ip_address: "203.0.113.7", email: "alice@example.com" },
      request: { url: "https://site.test/login?token=token-value", cookies: { mp: "cookie-value" }, headers: { a: "header-value" } },
      extra: { form: "form-value" },
      contexts: { state: { value: "context-value" } },
      breadcrumbs: [{ message: "breadcrumb-value" }],
      server_name: "host-value",
      tags: { reference: ID, url: "tag-value" },
      exception: {
        values: [
          {
            type: "Error",
            value: "no access for alice@example.com?token=token-value",
            stacktrace: {
              frames: [{ filename: "https://site.test/a.js?token=token-value", lineno: 3, vars: { password: "var-value" } }],
            },
          },
        ],
      },
    } as unknown as ErrorEvent;
    const sent = JSON.stringify(sanitizeEvent(event));
    expect(sent).not.toMatch(/alice|203\.0\.113|[a-z]+-value/);
    expect(JSON.parse(sent)).toMatchObject({
      event_id: "e1",
      tags: { reference: ID },
      exception: { values: [{ type: "Error", stacktrace: { frames: [{ filename: "https://site.test/a.js", lineno: 3 }] } }] },
    });
  });

  it("removes credentials and emails from text", () => {
    expect(redact("password=hunter2 Bearer abcdefghijklmnopqrst postgres://u:pw@db eyJa.b.c bob@example.com")).toBe(
      "password=*** Bearer *** postgres://u:***@db *** [email]",
    );
  });

  it("has everything Sentry collects by itself turned off", () => {
    expect(sentryOptions.defaultIntegrations).toBe(false);
    expect(sentryOptions).not.toHaveProperty("tracesSampleRate");
    expect(sentryOptions).not.toHaveProperty("replaysSessionSampleRate");
    expect(Object.values(sentryOptions.dataCollection).flat().every((value) => !value)).toBe(true);
  });
});
