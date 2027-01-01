import Link from "next/link";

import { SiteShell } from "@/components/layout/SiteShell";
import { EmptyState } from "@/components/ui/primitives";

// Rendered directly inside the root layout, so it brings the normal header and footer itself.
export default function NotFound() {
  return (
    <SiteShell>
      <div className="mx-auto max-w-xl py-8">
        <EmptyState title="Page not found">
          <Link href="/markets" className="text-accent hover:underline">
            Back to markets
          </Link>
        </EmptyState>
      </div>
    </SiteShell>
  );
}
