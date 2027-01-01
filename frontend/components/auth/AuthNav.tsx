"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";

import { Skeleton } from "@/components/ui/primitives";
import { useAuth } from "@/lib/auth";

export function AuthNav() {
  const { status, user, logout } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  if (status !== "authenticated") {
    // From the landing page, sign-in goes to its default destination instead of back to the landing page.
    const next = pathname && !["/", "/login", "/register"].includes(pathname) ? `?next=${encodeURIComponent(pathname)}` : "";
    const signIn = (className: string) => (
      <Link href={`/login${next}`} className={`btn btn-md btn-primary ${className}`}>
        Sign in
      </Link>
    );
    if (status === "anonymous") return signIn("");
    // Restoring the session can take a minute while the backend wakes up, so offer sign-in right away unless this
    // browser was signed in last time.
    return (
      <>
        {signIn("when-signed-out")}
        <Skeleton className="when-signed-in h-7.5 w-16" />
      </>
    );
  }
  return (
    <div className="flex items-center gap-2 text-[13px]">
      <Link
        href="/account"
        title={user?.email}
        aria-label={`Account settings for ${user?.display_name}`}
        className="max-w-32 truncate text-secondary hover:text-primary"
      >
        <span className="hidden sm:inline">{user?.display_name}</span>
        <span className="sm:hidden">Account</span>
      </Link>
      <button
        type="button"
        onClick={async () => {
          await logout();
          router.push("/");
        }}
        className="btn btn-md"
      >
        Sign out
      </button>
    </div>
  );
}
