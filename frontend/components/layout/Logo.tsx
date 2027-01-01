import Link from "next/link";

const className = "text-[15px] font-semibold tracking-tight text-primary";

/** Goes to the landing page, or to the markets page for signed-in visitors. CSS shows one of the two (lib/signedIn.ts). */
export function Logo() {
  return (
    <>
      <Link href="/" className={`when-signed-out ${className}`}>
        MarketPulse
      </Link>
      <Link href="/markets" className={`when-signed-in ${className}`}>
        MarketPulse
      </Link>
    </>
  );
}
