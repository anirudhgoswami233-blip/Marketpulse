import type { Instrumentation } from "next";

import { digestOf } from "@/lib/report";

export const onRequestError: Instrumentation.onRequestError = async (error, request, context) => {
  if (process.env.NEXT_RUNTIME === "nodejs" && process.env.NEXT_PUBLIC_SENTRY_DSN) {
    const { capture } = await import("@/lib/sentry.server");
    // The route's pattern, not request.path: that has the query string.
    await capture(error, { route: context.routePath, method: request.method, reference: digestOf(error) ?? "none" });
  }
};
