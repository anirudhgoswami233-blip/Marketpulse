import Link from "next/link";
import { Suspense, type ReactNode } from "react";

import { AuthNav } from "@/components/auth/AuthNav";
import { Logo } from "@/components/layout/Logo";
import { MainNav } from "@/components/layout/MainNav";
import { ThemeToggle } from "@/components/layout/ThemeToggle";
import { SearchBox } from "@/components/search/SearchBox";
import { Skeleton } from "@/components/ui/primitives";

/** The header and footer of every page except the landing page, which has its own. */
export function SiteShell({ children }: { children: ReactNode }) {
  return (
    <>
      <header className="sticky top-0 z-30 border-b border-border bg-surface">
        <div className="relative mx-auto flex max-w-7xl flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2">
          <Logo className="text-[15px] font-semibold tracking-tight text-primary" />
          {/* MainNav highlights the current route (usePathname), which is request-time data on dynamic routes. */}
          <Suspense fallback={<Skeleton className="h-7 w-20 xl:w-[38rem]" />}>
            <MainNav />
          </Suspense>
          <div className="order-last w-full sm:order-none sm:ml-auto sm:flex sm:w-auto sm:flex-1 sm:justify-end">
            <SearchBox globalShortcut />
          </div>
          <div className="ml-auto flex items-center gap-2 sm:ml-0">
            <ThemeToggle />
            {/* AuthNav reads the current path (for ?next=), which is request-time data on dynamic routes. */}
            <Suspense fallback={<Skeleton className="h-7 w-16" />}>
              <AuthNav />
            </Suspense>
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-4">{children}</main>
      <footer className="border-t border-border px-4 py-3 text-center text-xs text-muted">
        Data from Finnhub, Twelve Data and FRED; may be delayed. Paper trading uses virtual money. Educational
        information, not financial advice.{" "}
        <Link href="/" className="text-accent hover:underline">
          About MarketPulse
        </Link>
      </footer>
    </>
  );
}
