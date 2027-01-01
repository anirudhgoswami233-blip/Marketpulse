/*
 * Checks that the landing page opens while the backend is asleep. Run after `npm run build`.
 *
 * It starts the built site in front of a stand-in backend that accepts requests and never answers, then loads `/`.
 * The page must arrive whole, with its text and both buttons in the HTML, and without asking the backend for anything.
 * /markets is requested as well, to prove the stand-in would have noticed.
 */
import { createServer } from "node:http";

import { HOST, assert, listen, startBuiltSite } from "./built-site.mjs";

const LIMIT_MS = 3_000;

const asked = [];
let onAsked = () => {};
const backend = createServer((request) => {
  asked.push(request.url);
  onAsked();
});
let site;
try {
  const backendUrl = `http://${HOST}:${await listen(backend)}`;
  site = await startBuiltSite({ API_BASE_URL: backendUrl });

  const started = Date.now();
  const response = await fetch(`${site.url}/`, { signal: AbortSignal.timeout(LIMIT_MS) }).catch((error) => {
    throw new Error(`/ didn't load within ${LIMIT_MS} ms while the backend was silent (${error.name}).`);
  });
  const html = await response.text().catch(() => {
    throw new Error(`/ started but didn't finish within ${LIMIT_MS} ms while the backend was silent.`);
  });
  const took = Date.now() - started;
  assert(response.status === 200, `/ answered ${response.status}.`);
  for (const text of ["Follow global markets", "Explore the markets", "Create an account", "They failed."]) {
    assert(html.includes(text), `/ arrived without "${text}" in its HTML.`);
  }
  assert(asked.length === 0, `Loading / asked the backend for ${asked.join(", ")}.`);

  const noticed = new Promise((resolve) => (onAsked = () => resolve(true)));
  const gaveUp = new Promise((resolve) => setTimeout(() => resolve(false), 15_000).unref());
  const abort = new AbortController();
  fetch(`${site.url}/markets`, { signal: abort.signal })
    .then((markets) => markets.text())
    .catch(() => {}); // it can't finish: the backend never answers
  assert(await Promise.race([noticed, gaveUp]), "/markets didn't reach the stand-in backend, so this check proves nothing.");
  abort.abort();
  console.log(`/ loads in ${took} ms without the backend.`);
} catch (error) {
  console.error(`Landing page check failed: ${error.message}`);
  process.exitCode = 1;
} finally {
  site?.stop();
  backend.closeAllConnections();
  backend.close();
}
