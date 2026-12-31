"use client";

import { ErrorState } from "@/components/ui/status";
import { useCrashReference } from "@/lib/useCrashReference";

// Route-level safety net: sections handle their own errors, so reaching this means something unexpected broke.
export default function RouteError({ error, retry }: { error: unknown; retry: () => void }) {
  const reference = useCrashReference(error);
  return (
    <div className="mx-auto max-w-xl py-8">
      <ErrorState message="This page hit an unexpected problem." reference={reference} onRetry={retry} />
    </div>
  );
}
