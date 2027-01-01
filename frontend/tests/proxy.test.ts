// @vitest-environment node
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CLIENT_IP_HEADER, SECRET_HEADER, config, proxy } from "@/proxy";

const SECRET = "test-proxy-secret-that-is-long-enough-123";

function send(headers: Record<string, string>) {
  return proxy(new NextRequest("https://site.test/api/v1/auth/login", { method: "POST", headers }));
}

/** Next passes changed request headers on as x-middleware-request-*, and lists every header it keeps. */
function forwarded(response: Response, name: string): string | null {
  const kept = (response.headers.get("x-middleware-override-headers") ?? "").split(",");
  return kept.includes(name) ? response.headers.get(`x-middleware-request-${name}`) : null;
}

describe("sign-in proxy", () => {
  beforeEach(() => {
    vi.stubEnv("PROXY_SHARED_SECRET", SECRET);
    vi.stubEnv("API_BASE_URL", "https://api.test/");
  });
  afterEach(() => vi.unstubAllEnvs());

  it("sends the visitor's IP with the secret to the backend", () => {
    const response = send({ "x-forwarded-for": "203.0.113.9", cookie: "a=b" });
    expect(response.headers.get("x-middleware-rewrite")).toBe("https://api.test/api/v1/auth/login");
    expect(forwarded(response, SECRET_HEADER)).toBe(SECRET);
    expect(forwarded(response, CLIENT_IP_HEADER)).toBe("203.0.113.9");
    expect(forwarded(response, "cookie")).toBe("a=b");
  });

  it("replaces a visitor's own copies of the headers", () => {
    const response = send({
      "x-forwarded-for": "203.0.113.9",
      [SECRET_HEADER]: "guess",
      "X-MarketPulse-Client-IP": "198.51.100.1",
    });
    expect(forwarded(response, SECRET_HEADER)).toBe(SECRET);
    expect(forwarded(response, CLIENT_IP_HEADER)).toBe("203.0.113.9");
  });

  it.each([
    ["the secret isn't set", { PROXY_SHARED_SECRET: "" }, { "x-forwarded-for": "203.0.113.9" }],
    ["there is no client IP", {}, {}],
  ])("still removes a visitor's copies when %s", (_name, env, headers) => {
    for (const [key, value] of Object.entries(env)) vi.stubEnv(key, value);
    const response = send({ ...headers, [SECRET_HEADER]: "guess", [CLIENT_IP_HEADER]: "198.51.100.1" });
    expect(forwarded(response, SECRET_HEADER)).toBeNull();
    expect(forwarded(response, CLIENT_IP_HEADER)).toBeNull();
  });

  it("runs only for the routes that check a password", () => {
    expect(config.matcher).toEqual([
      "/api/v1/auth/login",
      "/api/v1/auth/register",
      "/api/v1/auth/password",
      "/api/v1/auth/delete-account",
    ]);
  });
});
