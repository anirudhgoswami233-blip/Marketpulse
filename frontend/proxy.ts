import { NextResponse, type NextRequest } from "next/server";

/*
 * Sign-in, registration and the account pages' password checks are rate limited by the visitor's IP. The backend can't work that IP out itself:
 * it only sees Vercel, and anyone can call it directly with made-up headers. So for these routes this proxy
 * sends the IP along with a secret that only Vercel and the backend know (backend/app/core/client_network.py).
 *
 * Every other /api/v1/* call uses the plain rewrite in next.config.ts and doesn't run this code.
 */

export const SECRET_HEADER = "x-marketpulse-proxy-secret";
export const CLIENT_IP_HEADER = "x-marketpulse-client-ip";

// Every route that checks a password. Next.js needs a literal list here.
export const config = {
  matcher: [
    "/api/v1/auth/login",
    "/api/v1/auth/register",
    "/api/v1/auth/password",
    "/api/v1/auth/delete-account",
  ],
};

export function proxy(request: NextRequest): NextResponse {
  const headers = new Headers(request.headers);
  // Never pass on a visitor's own copy of these, whatever happens below.
  headers.delete(SECRET_HEADER);
  headers.delete(CLIENT_IP_HEADER);

  // Server-only: a NEXT_PUBLIC_ name would put the secret in the browser.
  const secret = process.env.PROXY_SHARED_SECRET?.trim();
  // Vercel overwrites X-Forwarded-For with the connecting IP, so visitors can't fake it here:
  // https://vercel.com/docs/headers/request-headers#x-forwarded-for
  const ip = request.headers.get("x-forwarded-for")?.split(",")[0]?.trim();
  if (secret && ip) {
    headers.set(SECRET_HEADER, secret);
    headers.set(CLIENT_IP_HEADER, ip);
  } else if (process.env.VERCEL) {
    console.warn(`Can't identify visitors to the backend: ${secret ? "no client IP" : "PROXY_SHARED_SECRET is not set"}`);
  }

  const backendUrl = process.env.API_BASE_URL?.replace(/\/+$/, "");
  if (!backendUrl) return NextResponse.next({ request: { headers } });
  const { pathname, search } = request.nextUrl;
  return NextResponse.rewrite(new URL(`${backendUrl}${pathname}${search}`), { request: { headers } });
}
