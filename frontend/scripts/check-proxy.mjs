/*
 * Checks that the production build really runs proxy.ts on sign-in and registration. Run after `npm run build`.
 *
 * The unit tests call proxy() directly, so they'd still pass if Next.js stopped picking the file up. This reads what
 * the build registered, then starts the built site in front of a stand-in backend and looks at what arrives there.
 */
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROUTES = ["/api/v1/auth/login", "/api/v1/auth/register"];
const HOST = "127.0.0.1";
const VISITOR_IP = "203.0.113.7";
const START_TIMEOUT_MS = 30_000;
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function assert(ok, message) {
  if (!ok) throw new Error(message);
}

async function checkBuild() {
  // Next.js lists a Node.js proxy in this file, under its older name.
  const file = path.join(root, ".next/server/functions-config-manifest.json");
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
    `The proxy should run on ${ROUTES.join(" and ")} only, but the build has: ${matched.join(", ") || "nothing"}.`,
  );
}

function listen(server) {
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, HOST, () => resolve(server.address().port));
  });
}

async function freePort() {
  const server = createServer();
  const port = await listen(server);
  await new Promise((resolve) => server.close(resolve));
  return port;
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
  const port = await freePort();
  const next = path.join(root, "node_modules/next/dist/bin/next");
  const site = spawn(process.execPath, [next, "start", "-H", HOST, "-p", String(port)], {
    cwd: root,
    env: { ...process.env, API_BASE_URL: `http://${HOST}:${backendPort}`, PROXY_SHARED_SECRET: secret },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let output = "";
  site.stdout.on("data", (chunk) => (output += chunk));
  site.stderr.on("data", (chunk) => (output += chunk));

  try {
    const deadline = Date.now() + START_TIMEOUT_MS;
    while (!output.includes("Ready")) {
      assert(site.exitCode === null && Date.now() < deadline, `The built site didn't start:\n${output}`);
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    for (const route of ROUTES) {
      await fetch(`http://${HOST}:${port}${route}`, {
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
    site.kill();
    backend.closeAllConnections();
    backend.close();
  }
}

try {
  await checkBuild();
  await checkRunning();
  console.log(`proxy.ts is in the build and runs on ${ROUTES.join(" and ")}.`);
} catch (error) {
  console.error(`Proxy check failed: ${error.message}`);
  process.exitCode = 1;
}
