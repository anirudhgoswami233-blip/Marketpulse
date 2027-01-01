/*
 * Checks that the production build really runs proxy.ts on every route that checks a password. Run after `npm run build`.
 *
 * The unit tests call proxy() directly, so they'd still pass if Next.js stopped picking the file up. This reads what
 * the build registered, then starts the built site in front of a stand-in backend and looks at what arrives there.
 */
import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";

import { HOST, ROOT, assert, listen, startBuiltSite } from "./built-site.mjs";

const ROUTES = [
  "/api/v1/auth/login",
  "/api/v1/auth/register",
  "/api/v1/auth/password",
  "/api/v1/auth/delete-account",
];
const VISITOR_IP = "203.0.113.7";

async function checkBuild() {
  // Next.js lists a Node.js proxy in this file, under its older name.
  const file = path.join(ROOT, ".next/server/functions-config-manifest.json");
  const manifest = JSON.parse(
    await readFile(file, "utf8").catch(() => {
      throw new Error("No production build found. Run `npm run build` first.");
    }),
  );
  const entry = manifest.functions?.["/_middleware"];
  assert(entry, "The build has no proxy: Next.js didn't pick up frontend/proxy.ts.");
  const matched = (entry.matchers ?? []).map((matcher) => matcher.originalSource).sort();
  assert(
    JSON.stringify(matched) === JSON.stringify([...ROUTES].sort()),
    `The proxy should run on ${ROUTES.join(", ")} only, but the build has: ${matched.join(", ") || "nothing"}.`,
  );
}

async function checkRunning() {
  const secret = randomUUID();
  const received = new Map();
  const backend = createServer((request, response) => {
    received.set(request.url, request.headers);
    request.resume();
    response.end("{}");
  });
  const backendPort = await listen(backend);
  let site;
  try {
    site = await startBuiltSite({ API_BASE_URL: `http://${HOST}:${backendPort}`, PROXY_SHARED_SECRET: secret });
    for (const route of ROUTES) {
      await fetch(`${site.url}${route}`, {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-forwarded-for": VISITOR_IP,
          "x-marketpulse-proxy-secret": "sent-by-visitor",
          "x-marketpulse-client-ip": "198.51.100.1",
        },
        body: "{}",
        signal: AbortSignal.timeout(10_000),
      });
      const headers = received.get(route);
      assert(headers, `${route} didn't reach the backend through the proxy.`);
      assert(headers["x-marketpulse-proxy-secret"] === secret, `${route} arrived without the proxy's own secret.`);
      assert(headers["x-marketpulse-client-ip"] === VISITOR_IP, `${route} arrived without the visitor's real IP.`);
    }
  } finally {
    site?.stop();
    backend.closeAllConnections();
    backend.close();
  }
}

try {
  await checkBuild();
  await checkRunning();
  console.log(`proxy.ts is in the build and runs on ${ROUTES.join(", ")}.`);
} catch (error) {
  console.error(`Proxy check failed: ${error.message}`);
  process.exitCode = 1;
}
