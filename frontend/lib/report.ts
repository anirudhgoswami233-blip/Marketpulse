/** Next.js gives an error from the server a digest, which its log line has too. */
export function digestOf(error: unknown): string | undefined {
  const digest = error instanceof Error ? (error as Error & { digest?: unknown }).digest : undefined;
  return typeof digest === "string" ? digest : undefined;
}

/** Report a crash that an error screen caught. Server errors were already reported by instrumentation.ts. */
export function reportCrash(error: unknown, reference: string): void {
  if (digestOf(error)) return;
  // Written out here (not imported) so the build can drop the import: from every bundle without a DSN, and always
  // from the server's, where this Sentry build doesn't exist.
  if (typeof window !== "undefined" && process.env.NEXT_PUBLIC_SENTRY_DSN) {
    import("@/lib/sentry.client").then(
      (sentry) => sentry.capture(error, reference),
      () => {}, // e.g. blocked by the browser; the error screen is already showing
    );
  }
}
