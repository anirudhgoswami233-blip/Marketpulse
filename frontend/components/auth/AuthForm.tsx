"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { MIN_SIGNUP_AGE, ageOn, blockSignup, signupBlocked } from "@/lib/age";
import { toApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useHydrated } from "@/lib/hooks";

const inputClass = "input";

const DEFAULT_NEXT = "/markets";
/** Backslashes and control characters: URL parsers rewrite or drop them, so a path containing one isn't what it seems. */
const UNSAFE_CHARS = /[\\\p{Cc}]/u;
/** Sign-in pages would loop, and API paths aren't pages. */
const NOT_A_DESTINATION = /^\/(login|register|api)(\/|$)/i;

/**
 * Where to go after sign-in. `next` comes from the query string, so anyone can set it: it is resolved the way the
 * browser would, and only a page on our own origin is accepted. The result is always a path, never an absolute URL.
 */
export function safeNext(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || UNSAFE_CHARS.test(raw)) return DEFAULT_NEXT;
  // The server render has no location; any fixed origin gives the same answer because only the path is returned.
  const origin = typeof window === "undefined" ? "http://localhost" : window.location.origin;
  try {
    const url = new URL(raw, origin);
    if (url.origin !== origin) return DEFAULT_NEXT;
    // Judge the path both as resolved and as decoded, so an encoded form can't pass where the plain one is refused.
    for (const path of [url.pathname, decodeURIComponent(url.pathname)]) {
      if (path.startsWith("//") || UNSAFE_CHARS.test(path) || NOT_A_DESTINATION.test(path)) return DEFAULT_NEXT;
    }
    return url.pathname + url.search + url.hash;
  } catch {
    return DEFAULT_NEXT; // not a valid URL, or malformed percent-encoding
  }
}

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const { status, login, register } = useAuth();
  const router = useRouter();
  const searchParams = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [refusedForAge, setRefusedForAge] = useState(false);
  const hydrated = useHydrated();
  const isLogin = mode === "login";
  const destination = safeNext(searchParams.get("next"));

  // Covers both a sign-in just now and someone already signed in who opens this page. Replacing the history entry keeps
  // Back from returning here, which would only send them forward again.
  useEffect(() => {
    if (status === "authenticated") router.replace(destination);
  }, [status, destination, router]);
  // A refusal for age sticks in this browser, so re-entering a different date doesn't get through.
  const blocked = !isLogin && (refusedForAge || (hydrated && signupBlocked()));

  const refuseForAge = () => {
    blockSignup();
    setRefusedForAge(true);
    setSubmitting(false);
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "");
    const password = String(form.get("password") ?? "");
    const birthDate = String(form.get("birthDate") ?? "");
    setError(null);
    if (!isLogin) {
      // Checked before anything is sent: an under-age visitor's email and password never leave the browser.
      const age = ageOn(birthDate, new Date());
      if (!Number.isFinite(age) || age < 0 || age > 120) {
        setError("Please enter your date of birth.");
        return;
      }
      if (age < MIN_SIGNUP_AGE) {
        refuseForAge();
        return;
      }
    }
    setSubmitting(true);
    try {
      if (mode === "login") {
        await login(email, password);
      } else {
        await register({
          email,
          password,
          displayName: String(form.get("displayName") ?? ""),
          timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
          birthDate,
        });
      }
    } catch (err) {
      const apiError = toApiError(err);
      if (apiError.code === "age_restricted") {
        refuseForAge();
        return;
      }
      setError(apiError.text);
      setSubmitting(false);
    }
  };

  if (status === "authenticated") {
    return (
      <p role="status" className="text-[13px] text-secondary">
        You&apos;re signed in. Taking you there now.{" "}
        <Link href={destination} className="text-accent hover:underline">
          Continue
        </Link>
      </p>
    );
  }

  if (blocked) {
    return (
      <div role="alert" className="space-y-2 text-[13px]">
        <p className="font-medium text-primary">We can&apos;t create an account for you.</p>
        <p className="text-secondary">
          You don&apos;t meet the requirements to sign up. You can still browse markets, charts and the screener without
          an account.
        </p>
        <Link href="/markets" className="text-accent hover:underline">
          Back to markets
        </Link>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} className="space-y-3" noValidate>
      {!isLogin && (
        <label className="block space-y-1 text-[13px]">
          <span className="text-secondary">Display name (optional)</span>
          <input name="displayName" autoComplete="nickname" maxLength={80} className={inputClass} />
        </label>
      )}
      <label className="block space-y-1 text-[13px]">
        <span className="text-secondary">Email</span>
        <input name="email" type="email" required autoComplete="email" className={inputClass} />
      </label>
      <label className="block space-y-1 text-[13px]">
        <span className="text-secondary">Password</span>
        <input
          name="password"
          type="password"
          required
          minLength={isLogin ? undefined : 8}
          autoComplete={isLogin ? "current-password" : "new-password"}
          className={inputClass}
          aria-describedby={isLogin ? undefined : "password-hint"}
        />
        {!isLogin && (
          <span id="password-hint" className="text-xs text-muted">
            At least 8 characters.
          </span>
        )}
      </label>
      {!isLogin && (
        <label className="block space-y-1 text-[13px]">
          <span className="text-secondary">Date of birth</span>
          <input
            name="birthDate"
            type="date"
            required
            autoComplete="bday"
            className={inputClass}
            aria-describedby="birth-date-hint"
          />
          <span id="birth-date-hint" className="text-xs text-muted">
            Used once to check eligibility. We don&apos;t store it.
          </span>
        </label>
      )}
      {error && (
        <p role="alert" className="notice text-down">
          {error}
        </p>
      )}
      <button
        type="submit"
        disabled={submitting}
        className="btn btn-md btn-primary w-full"
      >
        {submitting ? (isLogin ? "Signing in…" : "Creating account…") : isLogin ? "Sign in" : "Create account"}
      </button>
      <p className="text-center text-[13px] text-secondary">
        {isLogin ? "New to MarketPulse? " : "Already have an account? "}
        <Link
          href={`${isLogin ? "/register" : "/login"}${searchParams.get("next") ? `?next=${encodeURIComponent(destination)}` : ""}`}
          className="text-accent hover:underline"
        >
          {isLogin ? "Create an account" : "Sign in"}
        </Link>
      </p>
    </form>
  );
}
