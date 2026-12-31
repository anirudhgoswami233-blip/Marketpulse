// Loaded only when a DSN is set (instrumentation-client.ts, lib/report.ts).
import * as Sentry from "@sentry/nextjs";

import { sentryOptions } from "@/lib/telemetry";

Sentry.init({
  ...sentryOptions,
  environment: process.env.NEXT_PUBLIC_VERCEL_ENV || process.env.NODE_ENV,
  release: process.env.NEXT_PUBLIC_VERCEL_GIT_COMMIT_SHA,
  integrations: [Sentry.globalHandlersIntegration(), Sentry.linkedErrorsIntegration(), Sentry.dedupeIntegration()],
});

export function capture(error: unknown, reference: string): void {
  Sentry.captureException(error, { tags: { reference } });
}
