import Link from "next/link";

import { Logo } from "@/components/layout/Logo";
import { Dot } from "./Dot";

const SECTIONS = [
  { href: "#signals", label: "Signals" },
  { href: "#markets", label: "Markets" },
  { href: "#backtest", label: "Backtest" },
];

export function LandingHeader() {
  return (
    <header className="lp-header">
      <div className="lp-wrap">
        <Logo className="lp-logo">
          MarketPulse
          <Dot />
        </Logo>
        <nav aria-label="On this page">
          {SECTIONS.map(({ href, label }) => (
            <a key={href} href={href}>
              {label}
            </a>
          ))}
        </nav>
        {/* "Sign in" sets the width and "Dashboard" lies over it, so switching between the two can't move the menu. */}
        <div className="lp-account">
          <Link href="/login" className="lp-btn lp-btn-small when-signed-out keep-space">
            Sign in
          </Link>
          <Link href="/markets" className="lp-btn lp-btn-small when-signed-in keep-space">
            Dashboard
          </Link>
        </div>
      </div>
    </header>
  );
}
