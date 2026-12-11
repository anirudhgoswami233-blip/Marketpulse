"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { NAV_GROUPS } from "@/components/layout/MainNav";
import { api, toApiError } from "@/lib/api";
import type { SymbolInfo } from "@/types/api";

const DEBOUNCE_MS = 250;

type Result = { kind: "results"; results: SymbolInfo[] } | { kind: "error"; message: string };
type State = { kind: "idle" } | { kind: "loading" } | Result;

type PageOption = { type: "page"; href: string; label: string; group: string };
type SymbolOption = { type: "symbol"; item: SymbolInfo };
type Option = PageOption | SymbolOption;

// Flat list of navigable pages, built once from the nav — the palette's "go to page" entries.
const PAGES: PageOption[] = NAV_GROUPS.flatMap((group) =>
  group.links.map((link) => ({ type: "page", href: link.href, label: link.label, group: group.label })),
);

/**
 * Header search / command palette: queries our symbol directory (never the data provider) as you type.
 * By default picking a result opens its stock page; pass `onSelect` to use it as a picker instead
 * (e.g. "add to watchlist"). `globalShortcut` makes ⌘K / Ctrl-K open it from anywhere and turns it into a
 * command palette — matching pages are listed alongside symbol matches — so use it for the one header search.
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

  // ⌘K / Ctrl-K opens the header palette from anywhere.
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

  // Stable reference (unlike a fresh `[]` each render) so the options memo below only recomputes on change.
  const results = useMemo<SymbolInfo[]>(
    () => (result?.key === requestKey && result.value.kind === "results" ? result.value.results : []),
    [result, requestKey],
  );

  // In command mode (the header), matching pages lead the list; with no query every page is offered.
  const pageOptions = useMemo<PageOption[]>(() => {
    if (!globalShortcut) return [];
    const needle = q.toLowerCase();
    if (!needle) return PAGES;
    return PAGES.filter(
      (p) => p.label.toLowerCase().includes(needle) || p.group.toLowerCase().includes(needle),
    );
  }, [globalShortcut, q]);

  const options: Option[] = useMemo(
    () => [...pageOptions, ...results.map((item): SymbolOption => ({ type: "symbol", item }))],
    [pageOptions, results],
  );

  // Command mode shows the dropdown on focus (to offer pages); picker/plain mode only once there's a query.
  const showDropdown = open && (globalShortcut || q.length > 0);

  const goPage = (href: string) => {
    setOpen(false);
    setQuery("");
    setActive(-1);
    router.push(href);
  };

  const go = (symbol: SymbolInfo) => {
    setOpen(false);
    setQuery("");
    setActive(-1);
    if (onSelect) onSelect(symbol);
    else router.push(`/stock/${encodeURIComponent(symbol.symbol)}`);
  };

  const choose = (option: Option) => {
    if (option.type === "page") goPage(option.href);
    else go(option.item);
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActive((i) => Math.min(i + 1, options.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => Math.max(i - 1, -1));
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (active >= 0 && options[active]) choose(options[active]);
      else if (q && !onSelect) {
        setOpen(false);
        router.push(`/search?q=${encodeURIComponent(q)}`);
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
        aria-expanded={showDropdown}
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
      {showDropdown && (
        <div
          id={listId}
          role="listbox"
          className="absolute z-20 mt-1 w-full overflow-hidden rounded-sm border border-border-strong bg-surface"
        >
          {pageOptions.length > 0 && (
            <>
              <div className="section-label px-2.5 pt-2 pb-1">Pages</div>
              {pageOptions.map((page, index) => {
                const className = `flex w-full items-center justify-between gap-3 px-2.5 py-1.5 text-left text-[13px] ${
                  index === active ? "bg-surface-2" : "hover:bg-surface-2"
                }`;
                return (
                  <Link
                    key={page.href}
                    id={`${listId}-${index}`}
                    role="option"
                    aria-selected={index === active}
                    className={className}
                    href={page.href}
                    onClick={() => {
                      setOpen(false);
                      setQuery("");
                      setActive(-1);
                    }}
                  >
                    <span className="min-w-0 truncate font-medium text-primary">{page.label}</span>
                    <span className="shrink-0 text-2xs text-muted">{page.group} · Page</span>
                  </Link>
                );
              })}
            </>
          )}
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
          {state.kind === "results" && results.length === 0 && pageOptions.length === 0 && (
            <div className="px-2.5 py-2 text-[13px] text-secondary">No matches for “{q}”.</div>
          )}
          {results.length > 0 && globalShortcut && (
            <div className="section-label px-2.5 pt-2 pb-1">Symbols</div>
          )}
          {results.map((item, i) => {
            const index = pageOptions.length + i;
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
                  setActive(-1);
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
