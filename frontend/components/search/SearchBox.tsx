"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, useSyncExternalStore } from "react";

import { api, toApiError } from "@/lib/api";
import type { SymbolInfo } from "@/types/api";

const DEBOUNCE_MS = 250;

type Result = { kind: "results"; results: SymbolInfo[] } | { kind: "error"; message: string };
type State = { kind: "idle" } | { kind: "loading" } | Result;

/**
 * Header search: queries our symbol directory (never the data provider) as you type. By default picking a
 * result opens its stock page; pass `onSelect` to use it as a picker instead (e.g. "add to watchlist").
 * `globalShortcut` makes ⌘K / Ctrl-K focus this input from anywhere — use it for the one header search only.
 */
export function SearchBox({
  autoFocus = false,
  onSelect,
  placeholder = "Search symbol or company…",
  label = "Search stocks, ETFs and forex pairs",
  globalShortcut = false,
}: {
  autoFocus?: boolean;
  onSelect?: (symbol: SymbolInfo) => void;
  placeholder?: string;
  label?: string;
  globalShortcut?: boolean;
}) {
  const router = useRouter();
  const listId = useId();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [retryToken, setRetryToken] = useState(0);
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  // Client-only so the ⌘/Ctrl hint never mismatches during hydration ("" on the server and first paint).
  const shortcutHint = useSyncExternalStore(
    () => () => {},
    () => (/mac|iphone|ipad/i.test(navigator.userAgent) ? "⌘K" : "Ctrl K"),
    () => "",
  );

  // Results are tagged with the query they answer, so typing shows "Searching…" without extra state.
  const q = query.trim();
  const requestKey = `${q}|${retryToken}`;
  const [result, setResult] = useState<{ key: string; value: Result } | null>(null);
  const state: State = !q ? { kind: "idle" } : result?.key === requestKey ? result.value : { kind: "loading" };

  useEffect(() => {
    if (!q) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const data = await api.search(q, 8, { signal: controller.signal });
        setResult({ key: requestKey, value: { kind: "results", results: data.results } });
        setActive(-1);
      } catch (error) {
        if (controller.signal.aborted) return;
        setResult({ key: requestKey, value: { kind: "error", message: toApiError(error).message } });
      }
    }, DEBOUNCE_MS);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [q, requestKey]);

  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  // ⌘K / Ctrl-K focuses the header search from anywhere.
  useEffect(() => {
    if (!globalShortcut) return;
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        inputRef.current?.focus();
        setOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [globalShortcut]);

  const results = state.kind === "results" ? state.results : [];

  const go = (symbol: SymbolInfo) => {
    setOpen(false);
    setQuery("");
    if (onSelect) onSelect(symbol);
    else router.push(`/stock/${encodeURIComponent(symbol.symbol)}`);
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActive((i) => Math.min(i + 1, results.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => Math.max(i - 1, -1));
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (active >= 0 && results[active]) go(results[active]);
      else if (query.trim() && !onSelect) {
        setOpen(false);
        router.push(`/search?q=${encodeURIComponent(query.trim())}`);
      }
    } else if (event.key === "Escape") {
      setOpen(false);
    }
  };

  return (
    <div ref={containerRef} className="relative w-full max-w-md">
      <input
        ref={inputRef}
        type="search"
        role="combobox"
        aria-expanded={open && query.trim().length > 0}
        aria-controls={listId}
        aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined}
        aria-label={label}
        placeholder={placeholder}
        autoFocus={autoFocus}
        value={query}
        onChange={(event) => {
          setQuery(event.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
        className={`input h-7 py-0 text-[13px] ${globalShortcut ? "pr-12" : ""}`}
      />
      {globalShortcut && shortcutHint && !query && (
        <kbd
          aria-hidden
          className="pointer-events-none absolute right-1.5 top-1/2 -translate-y-1/2 rounded-sm border border-border px-1 text-2xs text-muted"
        >
          {shortcutHint}
        </kbd>
      )}
      {open && query.trim() && (
        <div
          id={listId}
          role="listbox"
          className="absolute z-20 mt-1 w-full overflow-hidden rounded-sm border border-border-strong bg-surface"
        >
          {state.kind === "loading" && (
            <div role="status" className="px-2.5 py-2 text-[13px] text-secondary">
              Searching…
            </div>
          )}
          {state.kind === "error" && (
            <div role="alert" className="flex items-center justify-between gap-2 px-2.5 py-2 text-[13px]">
              <span className="text-primary">{state.message}</span>
              <button
                type="button"
                className="text-xs font-medium text-accent"
                onClick={() => setRetryToken((n) => n + 1)}
              >
                Try again
              </button>
            </div>
          )}
          {state.kind === "results" && results.length === 0 && (
            <div className="px-2.5 py-2 text-[13px] text-secondary">No matches for “{query.trim()}”.</div>
          )}
          {results.map((item, index) => {
            const className = `flex w-full items-center justify-between gap-3 px-2.5 py-1.5 text-left text-[13px] ${
              index === active ? "bg-surface-2" : "hover:bg-surface-2"
            }`;
            const content = (
              <>
                <span className="min-w-0 truncate">
                  <span className="font-semibold text-primary">{item.display_symbol}</span>{" "}
                  <span className="text-secondary">{item.description}</span>
                </span>
                <span className="shrink-0 text-2xs text-muted">
                  {item.exchange} · {item.type || "—"}
                </span>
              </>
            );
            const common = {
              id: `${listId}-${index}`,
              role: "option" as const,
              "aria-selected": index === active,
              className,
            };
            return onSelect ? (
              <button key={`${item.symbol}-${item.exchange}`} type="button" {...common} onClick={() => go(item)}>
                {content}
              </button>
            ) : (
              <Link
                key={`${item.symbol}-${item.exchange}`}
                {...common}
                href={`/stock/${encodeURIComponent(item.symbol)}`}
                onClick={() => {
                  setOpen(false);
                  setQuery("");
                }}
              >
                {content}
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}
