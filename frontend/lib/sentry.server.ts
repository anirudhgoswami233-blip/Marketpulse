// Loaded only when a DSN is set (instrumentation.ts).
import * as Sentry from "@sentry/nextjs";

import { sentryOptions } from "@/lib/telemetry";

Sentry.init({
  ...sentryOptions,
  environment: process.env.VERCEL_ENV || process.env.NODE_ENV,
  release: process.env.VERCEL_GIT_COMMIT_SHA,
  enableOpenTelemetrySetup: false,
  integrations: [Sentry.linkedErrorsIntegration(), Sentry.dedupeIntegration()],
});

export async function capture(error: unknown, tags: Record<string, string>): Promise<void> {
  Sentry.captureException(error, { tags });
  // The function may be frozen as soon as the response is done.
  await Sentry.flush(2000);
}
