import Link from "next/link";
import type { ReactNode } from "react";

/** Goes to the landing page, or to the markets page for signed-in visitors. CSS shows one of the two (lib/signedIn.ts). */
export function Logo({ className, children = "MarketPulse" }: { className: string; children?: ReactNode }) {
  return (
    <>
      <Link href="/" className={`when-signed-out ${className}`}>
        {children}
      </Link>
      <Link href="/markets" className={`when-signed-in ${className}`}>
        {children}
      </Link>
    </>
  );
}
