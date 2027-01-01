import { Analytics } from "@vercel/analytics/next";
import type { Metadata } from "next";
import { Geist } from "next/font/google";

import { AuthProvider } from "@/lib/auth";
import { signedInInitScript } from "@/lib/signedIn";
import { themeInitScript } from "@/lib/theme";

import "./globals.css";

// next/font downloads the font at build time and serves it from this site (no request to Google), with a
// size-adjusted fallback so the swap doesn't shift the layout.
const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"], display: "swap" });

export const metadata: Metadata = {
  title: { default: "MarketPulse", template: "%s · MarketPulse" },
  description: "Global markets, live quotes and a daily market brief.",
};

/** Shared by every page. Headers and footers live in (site)/layout.tsx and on the landing page. */
export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      data-scroll-behavior="smooth"
      suppressHydrationWarning
      className={`${geistSans.variable} h-full antialiased`}
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeInitScript }} />
        <script dangerouslySetInnerHTML={{ __html: signedInInitScript }} />
      </head>
      <body className="flex min-h-full flex-col">
        <AuthProvider>{children}</AuthProvider>
        {/* Vercel Web Analytics: page views only, no cookies. Inert outside Vercel deployments. */}
        <Analytics />
      </body>
    </html>
  );
}
