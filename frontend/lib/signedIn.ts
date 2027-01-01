// A "was signed in" note, so the first paint can show the right buttons without asking the backend (which may be
// asleep for a minute). It holds no token or personal data and gives no access: it only chooses between two sets of links.
//
// The note lives in localStorage; `data-signed-in` on <html> is what this page shows. Styles in globals.css
// (.when-signed-in / .when-signed-out) read the attribute, so with no script or no storage visitors see the signed-out set.

export const SIGNED_IN_STORAGE_KEY = "mp-signed-in";
const ATTRIBUTE = "data-signed-in";

/** Inline script for <head>: applies the note before first paint. Blocked storage counts as signed out. */
export const signedInInitScript = `(function(){try{if(localStorage.getItem("${SIGNED_IN_STORAGE_KEY}")==="1")document.documentElement.setAttribute("${ATTRIBUTE}","")}catch(e){}})()`;

export function rememberSignedIn(): void {
  document.documentElement.setAttribute(ATTRIBUTE, "");
  try {
    localStorage.setItem(SIGNED_IN_STORAGE_KEY, "1");
  } catch {
    // Storage blocked: the next visit starts with the signed-out version until the session is restored.
  }
}

/** The session is over (signed out or expired). */
export function forgetSignedIn(): void {
  showSignedOut();
  try {
    localStorage.removeItem(SIGNED_IN_STORAGE_KEY);
  } catch {
    // Storage blocked: there is no note to clear.
  }
}

/** Show the signed-out version on this page but keep the note: the backend couldn't be reached, so we don't know. */
export function showSignedOut(): void {
  document.documentElement.removeAttribute(ATTRIBUTE);
}
