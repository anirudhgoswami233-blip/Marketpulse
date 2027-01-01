"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { ApiError, apiRequest, type RequestOptions } from "@/lib/api";
import { forgetSignedIn, rememberSignedIn, showSignedOut } from "@/lib/signedIn";
import type { TokenResponse, User } from "@/types/api";

/*
 * Session model: the short-lived access token lives only in memory (never localStorage). The refresh token
 * is an httpOnly cookie the backend sets on /api/v1/auth, so JavaScript can't read it. On page load we
 * exchange the cookie for an access token; when an API call says the token expired we refresh once and retry.
 */

export type AuthStatus = "loading" | "authenticated" | "anonymous";

export interface RegisterInput {
  email: string;
  password: string;
  displayName?: string;
  timezone: string;
  /** YYYY-MM-DD. Checked against the minimum signup age by the server and not stored. */
  birthDate: string;
}

interface AuthContextValue {
  status: AuthStatus;
  user: User | null;
  login: (email: string, password: string) => Promise<void>;
  register: (input: RegisterInput) => Promise<void>;
  logout: () => Promise<void>;
  /** Every other device is signed out; this one continues with the new session the backend sends. */
  changePassword: (current: string, next: string) => Promise<void>;
  signOutEverywhere: () => Promise<void>;
  deleteAccount: (password: string, confirmation: string) => Promise<void>;
  /** An API request with the access token attached, refreshing it once if it has expired. */
  authRequest: <T>(path: string, options?: RequestOptions) => Promise<T>;
  /** Replace the cached profile after the user edits it (e.g. brief settings). */
  updateUser: (user: User) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

const REFRESH_RACE_RETRY_MS = 300;

// One refresh at a time per page: concurrent callers (StrictMode, parallel requests) share it, because each
// refresh rotates the cookie and a second concurrent refresh would present an already-used token.
let refreshInFlight: Promise<TokenResponse> | null = null;

async function requestRefresh(): Promise<TokenResponse> {
  const attempt = () => apiRequest<TokenResponse>("/api/v1/auth/refresh", { method: "POST", credentials: "include" });
  try {
    return await attempt();
  } catch (error) {
    // Another tab rotated the cookie a moment ago; the browser already holds the new one.
    if (error instanceof ApiError && error.code === "refresh_race") {
      await new Promise((resolve) => setTimeout(resolve, REFRESH_RACE_RETRY_MS));
      return attempt();
    }
    throw error;
  }
}

export function refreshSession(): Promise<TokenResponse> {
  refreshInFlight ??= requestRefresh().finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<User | null>(null);
  const tokenRef = useRef<string | null>(null);
  // Set once the visitor signs in, registers or signs out here. The session check from page load can still be waiting
  // for a sleeping backend by then, and its answer is out of date.
  const actedRef = useRef(false);

  const applySession = useCallback((session: TokenResponse | null) => {
    tokenRef.current = session?.access_token ?? null;
    setUser(session?.user ?? null);
    setStatus(session ? "authenticated" : "anonymous");
    if (session) rememberSignedIn();
  }, []);

  /** The session couldn't be refreshed. Only the backend's "no" ends it; an outage says nothing about the session. */
  const refreshFailed = useCallback(
    (error: unknown) => {
      applySession(null);
      const ended = error instanceof ApiError && error.status === 401 && error.code !== "refresh_race";
      if (ended) forgetSignedIn();
      else showSignedOut();
    },
    [applySession],
  );

  useEffect(() => {
    let cancelled = false;
    refreshSession()
      .then((session) => !cancelled && !actedRef.current && applySession(session))
      .catch((error) => !cancelled && !actedRef.current && refreshFailed(error));
    return () => {
      cancelled = true;
    };
  }, [applySession, refreshFailed]);

  const login = useCallback(
    async (email: string, password: string) => {
      const session = await apiRequest<TokenResponse>("/api/v1/auth/login", {
        method: "POST",
        credentials: "include",
        json: { email, password },
      });
      actedRef.current = true;
      applySession(session);
    },
    [applySession],
  );

  const register = useCallback(
    async (input: RegisterInput) => {
      const session = await apiRequest<TokenResponse>("/api/v1/auth/register", {
        method: "POST",
        credentials: "include",
        json: {
          email: input.email,
          password: input.password,
          display_name: input.displayName || null,
          timezone: input.timezone,
          birth_date: input.birthDate,
        },
      });
      actedRef.current = true;
      applySession(session);
    },
    [applySession],
  );

  const logout = useCallback(async () => {
    try {
      await apiRequest<void>("/api/v1/auth/logout", { method: "POST", credentials: "include" });
    } finally {
      actedRef.current = true;
      applySession(null);
      forgetSignedIn();
    }
  }, [applySession]);

  const authRequest = useCallback(
    async <T,>(path: string, options: RequestOptions = {}): Promise<T> => {
      const sent = tokenRef.current;
      const send = (token: string | null) =>
        apiRequest<T>(path, {
          ...options,
          headers: { ...options.headers, ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        });
      try {
        return await send(sent);
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 401) throw error;
        let session: TokenResponse;
        try {
          session = await refreshSession();
        } catch (refreshError) {
          refreshFailed(refreshError);
          // The session ended elsewhere. Public pages such as the calendar still work without one.
          if (sent && (options.method ?? "GET") === "GET") return send(null);
          throw error;
        }
        applySession(session);
        return send(session.access_token);
      }
    },
    [applySession, refreshFailed],
  );

  const changePassword = useCallback(
    async (current: string, next: string) => {
      const session = await authRequest<TokenResponse>("/api/v1/auth/password", {
        method: "POST",
        credentials: "include",
        json: { current_password: current, new_password: next },
      });
      actedRef.current = true;
      applySession(session);
    },
    [applySession, authRequest],
  );

  /** For requests that end the session. Unlike signing out, a failure here leaves the user signed in and told why. */
  const endSession = useCallback(
    async (path: string, json?: unknown) => {
      await authRequest<void>(path, { method: "POST", credentials: "include", json });
      actedRef.current = true;
      applySession(null);
      forgetSignedIn();
    },
    [applySession, authRequest],
  );
  const signOutEverywhere = useCallback(() => endSession("/api/v1/auth/sign-out-everywhere"), [endSession]);
  const deleteAccount = useCallback(
    (password: string, confirmation: string) => endSession("/api/v1/auth/delete-account", { password, confirmation }),
    [endSession],
  );

  const updateUser = useCallback((next: User) => setUser(next), []);

  const value = useMemo(
    () => ({
      status,
      user,
      login,
      register,
      logout,
      changePassword,
      signOutEverywhere,
      deleteAccount,
      authRequest,
      updateUser,
    }),
    [status, user, login, register, logout, changePassword, signOutEverywhere, deleteAccount, authRequest, updateUser],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}
