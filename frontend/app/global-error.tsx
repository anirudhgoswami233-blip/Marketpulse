"use client";

import { useCrashReference } from "@/lib/useCrashReference";

import "./globals.css";

// Replaces the whole page when the root layout itself breaks, so it can't rely on anything the layout provides.
export default function GlobalError({ error, retry }: { error: unknown; retry: () => void }) {
  const reference = useCrashReference(error);
  return (
    <html lang="en">
      <body>
        <title>Something went wrong · MarketPulse</title>
        <main role="alert" className="mx-auto max-w-xl space-y-3 px-4 py-8 text-[13px]">
          <h1 className="text-[15px] font-semibold text-primary">MarketPulse hit an unexpected problem.</h1>
          {reference && <p className="text-xs text-muted">Reference: {reference}</p>}
          <button type="button" onClick={retry} className="btn">
            Try again
          </button>
        </main>
      </body>
    </html>
  );
}
