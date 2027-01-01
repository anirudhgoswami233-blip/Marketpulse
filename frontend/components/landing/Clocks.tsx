"use client";

import { useNow } from "@/lib/hooks";

/** `hours` are the usual opening hours, shown instead of a clock when JavaScript is off. */
const PLACES = [
  { city: "New York", timeZone: "America/New_York", hours: "09:30–16:00" },
  { city: "London", timeZone: "Europe/London", hours: "08:00–16:30" },
  { city: "Mumbai", timeZone: "Asia/Kolkata", hours: "09:15–15:30" },
  { city: "Tokyo", timeZone: "Asia/Tokyo", hours: "09:00–15:30" },
];

export function Clocks() {
  // null until the page runs in the browser: the static HTML can't know the time.
  const now = useNow(10_000);
  return (
    <>
      <ul className="lp-clocks">
        {PLACES.map(({ city, timeZone, hours }) => (
          <li key={city}>
            <span>{city}</span>
            <time className="lp-needs-js">{now === null ? "--:--" : timeIn(timeZone, now)}</time>
            <span className="lp-no-js lp-hours">{hours}</span>
          </li>
        ))}
      </ul>
      <p className="lp-note lp-needs-js">Local time at each exchange, right now.</p>
      <p className="lp-note lp-no-js">Usual opening hours at each exchange, in local time.</p>
    </>
  );
}

function timeIn(timeZone: string, now: number): string {
  return new Intl.DateTimeFormat("en-GB", { timeZone, hour: "2-digit", minute: "2-digit" }).format(now);
}
