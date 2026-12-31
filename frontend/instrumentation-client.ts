// Without a DSN the condition is false at build time, so browsers never download Sentry.
if (process.env.NEXT_PUBLIC_SENTRY_DSN) {
  import("@/lib/sentry.client").catch(() => {});
}
