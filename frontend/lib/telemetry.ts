/*
 * What Sentry may receive, shared by the browser and the server. This file doesn't import Sentry, so it costs nothing
 * where no DSN is set.
 *
 * Only errors are sent: no tracing, replay, breadcrumbs or sessions. Every event is rebuilt from the fields listed
 * here, so data that a future SDK version collects isn't sent unless it's added below.
 */
import type { ErrorEvent } from "@sentry/nextjs";

/** Public by design (it only allows sending events), so the browser may have it. Empty turns Sentry off. */
const SENTRY_DSN = process.env.NEXT_PUBLIC_SENTRY_DSN;

const REDACTIONS: [RegExp, string][] = [
  [/\b(token|api_key|apikey|password|secret)=[^&\s'"]+/gi, "$1=***"],
  [/\bbearer\s+[\w.~+/=-]{16,}/gi, "Bearer ***"],
  [/\beyJ[\w-]+\.[\w-]+\.[\w-]+/g, "***"],
  [/(:\/\/[^\s:/@]*):[^\s@/]+@/g, "$1:***@"],
  [/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g, "[email]"],
];

export function redact(text: string): string {
  const secret = typeof window === "undefined" ? process.env.PROXY_SHARED_SECRET?.trim() : undefined;
  const start = secret ? text.replaceAll(secret, "***") : text;
  return REDACTIONS.reduce((result, [pattern, replacement]) => result.replace(pattern, replacement), start);
}

const withoutQuery = (url: string | undefined) => url?.split(/[?#]/)[0];

/** Tags we set ourselves. The SDK adds a few of its own, which aren't needed. */
const TAGS = ["reference", "route", "method"];

export function sanitizeEvent(event: ErrorEvent): ErrorEvent {
  return {
    type: undefined,
    event_id: event.event_id,
    timestamp: event.timestamp,
    level: event.level,
    platform: event.platform,
    environment: event.environment,
    release: event.release,
    message: event.message && redact(event.message),
    tags: Object.fromEntries(Object.entries(event.tags ?? {}).filter(([key]) => TAGS.includes(key))),
    exception: event.exception && {
      values: event.exception.values?.map((value) => ({
        type: value.type,
        value: value.value && redact(value.value),
        mechanism: value.mechanism && { type: value.mechanism.type, handled: value.mechanism.handled },
        stacktrace: value.stacktrace && {
          frames: value.stacktrace.frames?.map((frame) => ({
            filename: withoutQuery(frame.filename),
            function: frame.function,
            lineno: frame.lineno,
            colno: frame.colno,
            in_app: frame.in_app,
          })),
        },
      })),
    },
  };
}

/** Options for both runtimes. `defaultIntegrations: false` turns off everything Sentry collects by itself. */
export const sentryOptions = {
  dsn: SENTRY_DSN,
  defaultIntegrations: false as const,
  beforeSend: sanitizeEvent,
  maxBreadcrumbs: 0,
  sendClientReports: false,
  dataCollection: {
    userInfo: false,
    cookies: false,
    httpHeaders: false,
    httpBodies: [],
    urlQueryParams: false,
    databaseQueryData: false,
    queues: false,
    hostName: false,
    stackFrameVariables: false,
    frameContextLines: 0,
  },
};
