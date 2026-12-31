import { useEffect, useState } from "react";

import { digestOf, reportCrash } from "@/lib/report";

const newReference = () => Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("");

/** Reports a caught crash once and returns the reference to show, or undefined when nobody could look it up. */
export function useCrashReference(error: unknown): string | undefined {
  const digest = digestOf(error);
  const [own] = useState(() => newReference());
  const reference = digest ?? own;
  useEffect(() => reportCrash(error, reference), [error, reference]);
  return digest ?? (process.env.NEXT_PUBLIC_SENTRY_DSN ? own : undefined);
}
