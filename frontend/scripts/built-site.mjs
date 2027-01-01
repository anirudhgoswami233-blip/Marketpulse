/* Shared by the check-*.mjs scripts: runs the production build on a free local port. */
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const HOST = "127.0.0.1";
export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const START_TIMEOUT_MS = 30_000;

export function assert(ok, message) {
  if (!ok) throw new Error(message);
}

export function listen(server) {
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

/** Starts the built site with extra environment variables. Call `stop()` when done. */
export async function startBuiltSite(env) {
  const port = await freePort();
  const next = path.join(ROOT, "node_modules/next/dist/bin/next");
  const site = spawn(process.execPath, [next, "start", "-H", HOST, "-p", String(port)], {
    cwd: ROOT,
    env: { ...process.env, ...env },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let output = "";
  site.stdout.on("data", (chunk) => (output += chunk));
  site.stderr.on("data", (chunk) => (output += chunk));
  const stop = () => site.kill();
  try {
    const deadline = Date.now() + START_TIMEOUT_MS;
    while (!output.includes("Ready")) {
      assert(site.exitCode === null && Date.now() < deadline, `The built site didn't start:\n${output}`);
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
  } catch (error) {
    stop();
    throw error;
  }
  return { url: `http://${HOST}:${port}`, stop };
}
