"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { useBulkQuotes } from "@/components/portfolio/useBulkQuotes";
import { LiveQuotesProvider, useSharedLiveQuotes } from "@/components/markets/LiveQuotesProvider";
import { SearchBox } from "@/components/search/SearchBox";
import { WhatMatters } from "@/components/portfolio/WhatMatters";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { PriceTick } from "@/components/ui/PriceTick";
import { Sparkline } from "@/components/ui/Sparkline";
import { Card, ChangeText, EmptyState, Skeleton, SkeletonBlock } from "@/components/ui/primitives";
import { ErrorState, StaleBadge } from "@/components/ui/status";
import { toApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatCompact, formatPrice } from "@/lib/format";
import { mergeLiveTrade } from "@/lib/quotes";
import { useAuthedQuery } from "@/lib/useAuthedQuery";
import type { QuoteResult, SymbolInfo, Watchlist, WatchlistInsight } from "@/types/api";

type SortKey = "list" | "symbol" | "sector" | "price" | "change" | "mktcap" | "signal";
type SortState = { key: SortKey; dir: "asc" | "desc" };

const QUOTE_ERROR_TEXT: Record<NonNullable<QuoteResult["error"]>, string> = {
  unavailable: "No price data",
  not_found: "Unknown symbol",
  provider_error: "Price temporarily unavailable",
};

export function WatchlistsView() {
  const { authRequest } = useAuth();
  const { state, reload, mutate } = useAuthedQuery<Watchlist[]>("/api/v1/watchlists");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);

  if (state.kind === "loading") return <SkeletonBlock lines={8} label="Loading watchlists" />;
  if (state.kind === "error") {
    return <ErrorState message={state.error.message} retryable={state.error.retryable} reference={state.error.reference} onRetry={reload} />;
  }

  const lists = state.data;
  const selected = lists.find((w) => w.id === selectedId) ?? lists[0] ?? null;
  const replace = (updated: Watchlist) => mutate(lists.map((w) => (w.id === updated.id ? updated : w)));

  const run = async (action: () => Promise<void>) => {
    setActionError(null);
    setBusy(true);
    try {
      await action();
    } catch (error) {
      setActionError(toApiError(error).text);
    } finally {
      setBusy(false);
    }
  };

  const createList = (name: string) =>
    run(async () => {
      const created = await authRequest<Watchlist>("/api/v1/watchlists", { method: "POST", json: { name } });
      mutate([...lists, created]);
      setSelectedId(created.id);
    });

  const renameList = (name: string) =>
    run(async () => {
      if (!selected) return;
      replace(await authRequest<Watchlist>(`/api/v1/watchlists/${selected.id}`, { method: "PATCH", json: { name } }));
    });

  const deleteList = () =>
    run(async () => {
      if (!selected) return;
      await authRequest<void>(`/api/v1/watchlists/${selected.id}`, { method: "DELETE" });
      mutate(lists.filter((w) => w.id !== selected.id));
      setSelectedId(null);
      setConfirmDelete(false);
    });

  const addSymbol = (symbol: SymbolInfo) =>
    run(async () => {
      if (!selected) return;
      replace(
        await authRequest<Watchlist>(`/api/v1/watchlists/${selected.id}/items`, {
          method: "POST",
          json: { symbol: symbol.symbol },
        }),
      );
    });

  const removeSymbol = (symbol: string) =>
    run(async () => {
      if (!selected) return;
      await authRequest<void>(`/api/v1/watchlists/${selected.id}/items/${encodeURIComponent(symbol)}`, {
        method: "DELETE",
      });
      replace({ ...selected, symbols: selected.symbols.filter((s) => s.symbol !== symbol) });
    });

  return (
    <div className="space-y-3">
      <WhatMatters />
      <div className="flex flex-wrap items-center gap-1">
        <div className="flex flex-wrap items-center gap-1" role="tablist" aria-label="Your watchlists">
          {lists.map((w) => (
          <button
            key={w.id}
            type="button"
            role="tab"
            aria-selected={w.id === selected?.id}
            onClick={() => setSelectedId(w.id)}
            className={`tab ${w.id === selected?.id ? "" : "border-border"}`}
          >
            {w.name} <span className="tabular">({w.symbols.length})</span>
          </button>
          ))}
        </div>
        <NameForm label="New list" placeholder="List name" submitLabel="Create" disabled={busy} onSubmit={createList} />
      </div>

      {actionError && (
        <p role="alert" className="notice text-down">
          {actionError}
        </p>
      )}

      {!selected ? (
        <EmptyState title="You don't have any watchlists yet">Create one above to start tracking symbols.</EmptyState>
      ) : (
        <Card
          flush
          title={selected.name}
          action={
            <div className="flex flex-wrap items-center gap-2">
              <NameForm
                key={selected.id}
                label="Rename"
                placeholder="New name"
                submitLabel="Save"
                initial={selected.name}
                disabled={busy}
                onSubmit={renameList}
              />
              <button
                type="button"
                onClick={() => setConfirmDelete(true)}
                className="btn btn-danger"
              >
                Delete list
              </button>
            </div>
          }
        >
          <div className="max-w-md p-3">
            <SearchBox onSelect={addSymbol} placeholder="Add a symbol…" label={`Add a symbol to ${selected.name}`} />
          </div>
          <WatchlistTable watchlist={selected} onRemove={removeSymbol} busy={busy} />
        </Card>
      )}

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete “${selected?.name ?? ""}”?`}
        body="This removes the list and its symbols. It can't be undone."
        confirmLabel="Delete list"
        busy={busy}
        onConfirm={deleteList}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
}

function sortSymbols(
  symbols: SymbolInfo[],
  sort: SortState,
  bySymbol: Record<string, QuoteResult> | null,
  insightBySymbol: Record<string, WatchlistInsight>,
): SymbolInfo[] {
  if (sort.key === "list") return symbols;
  const factor = sort.dir === "asc" ? 1 : -1;
  const value = (s: SymbolInfo): number | string => {
    if (sort.key === "symbol") return s.display_symbol;
    if (sort.key === "sector") return insightBySymbol[s.symbol]?.industry ?? "";
    if (sort.key === "signal") return insightBySymbol[s.symbol]?.signal_score ?? Number.NEGATIVE_INFINITY;
    if (sort.key === "mktcap") {
      const cap = insightBySymbol[s.symbol]?.market_cap;
      return cap == null ? Number.NEGATIVE_INFINITY : Number(cap);
    }
    const data = bySymbol?.[s.symbol]?.quote?.data;
    const raw = sort.key === "price" ? data?.price : data?.change_pct;
    const n = raw == null ? Number.NaN : Number(raw);
    return Number.isNaN(n) ? Number.NEGATIVE_INFINITY : n; // missing values sink
  };
  return [...symbols].sort((a, b) => {
    const va = value(a);
    const vb = value(b);
    if (typeof va === "string" && typeof vb === "string") return va.localeCompare(vb) * factor;
    return ((va as number) - (vb as number)) * factor;
  });
}

function SortHeader({
  label,
  col,
  sort,
  onSort,
  num,
  className,
}: {
  label: string;
  col: SortKey;
  sort: SortState;
  onSort: (col: SortKey) => void;
  num?: boolean;
  className?: string;
}) {
  const active = sort.key === col;
  return (
    <th
      scope="col"
      aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}
      className={[num ? "num" : "", className ?? ""].filter(Boolean).join(" ") || undefined}
    >
      <button type="button" onClick={() => onSort(col)} className="inline-flex items-center gap-0.5 hover:text-primary">
        {label}
        <span aria-hidden className="w-2 text-[0.7em] text-muted">{active ? (sort.dir === "asc" ? "▲" : "▼") : ""}</span>
      </button>
    </th>
  );
}

function SignalCell({ label, score }: { label: string | null; score: number | null }) {
  if (!label) return <span className="text-muted">—</span>;
  const up = label.startsWith("Bull");
  const down = label.startsWith("Bear");
  const cls = up ? "text-up" : down ? "text-down" : "text-muted";
  const arrow = up ? "▲" : down ? "▼" : "●";
  return (
    <span className={`tabular ${cls}`} title={label}>
      <span aria-hidden className="text-[0.7em]">{arrow}</span>{" "}
      {score !== null ? (score > 0 ? `+${score}` : score) : label}
    </span>
  );
}

function WatchlistTable({
  watchlist,
  onRemove,
  busy,
}: {
  watchlist: Watchlist;
  onRemove: (symbol: string) => void;
  busy: boolean;
}) {
  const symbols = watchlist.symbols.map((s) => s.symbol);
  const quotes = useBulkQuotes(symbols);
  const insights = useAuthedQuery<WatchlistInsight[]>(`/api/v1/watchlists/${watchlist.id}/insights`);
  const [sort, setSort] = useState<SortState>({ key: "list", dir: "asc" });

  if (watchlist.symbols.length === 0) {
    return (
      <div className="px-3 pb-3">
        <EmptyState title="This watchlist is empty">Search above to add stocks, ETFs or forex pairs.</EmptyState>
      </div>
    );
  }
  if (quotes.state.kind === "error") {
    return (
      <div className="px-3 pb-3">
        <ErrorState message={quotes.state.error.message} retryable={quotes.state.error.retryable} reference={quotes.state.error.reference} onRetry={quotes.reload} />
      </div>
    );
  }
  const bySymbol = quotes.state.kind === "ready" ? quotes.state.bySymbol : null;
  const insightBySymbol: Record<string, WatchlistInsight> = {};
  if (insights.state.kind === "ready") for (const it of insights.state.data) insightBySymbol[it.symbol] = it;
  const streamable = watchlist.symbols.filter((s) => s.streamable).map((s) => s.symbol);

  const toggleSort = (col: SortKey) =>
    setSort((s) =>
      s.key === col
        ? { key: col, dir: s.dir === "asc" ? "desc" : "asc" }
        : { key: col, dir: col === "symbol" || col === "sector" ? "asc" : "desc" },
    );
  const ordered = sortSymbols(watchlist.symbols, sort, bySymbol, insightBySymbol);

  return (
    <LiveQuotesProvider symbols={streamable}>
      <div className="overflow-x-auto border-t border-border">
        <table className="data-table sm:min-w-[40rem]">
          <caption className="sr-only">Symbols in {watchlist.name}</caption>
          <thead>
            <tr>
              <SortHeader label="Symbol" col="symbol" sort={sort} onSort={toggleSort} />
              <th scope="col" className="max-sm:hidden">Name</th>
              <SortHeader label="Sector" col="sector" sort={sort} onSort={toggleSort} className="max-lg:hidden" />
              <th scope="col" className="max-md:hidden">1M</th>
              <SortHeader label="Price" col="price" sort={sort} onSort={toggleSort} num />
              <SortHeader label="Change" col="change" sort={sort} onSort={toggleSort} num />
              <SortHeader label="Mkt cap" col="mktcap" sort={sort} onSort={toggleSort} num className="max-lg:hidden" />
              <SortHeader label="Signal" col="signal" sort={sort} onSort={toggleSort} num />
              <th scope="col" className="num"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {ordered.map((symbol) => (
              <WatchlistRow
                key={symbol.symbol}
                symbol={symbol}
                result={bySymbol ? (bySymbol[symbol.symbol] ?? null) : undefined}
                insight={insightBySymbol[symbol.symbol]}
                onRemove={onRemove}
                busy={busy}
              />
            ))}
          </tbody>
        </table>
      </div>
    </LiveQuotesProvider>
  );
}

function WatchlistRow({
  symbol,
  result,
  insight,
  onRemove,
  busy,
}: {
  symbol: SymbolInfo;
  /** undefined while loading, null if missing from the response */
  result: QuoteResult | null | undefined;
  insight: WatchlistInsight | undefined;
  onRemove: (symbol: string) => void;
  busy: boolean;
}) {
  const { trades } = useSharedLiveQuotes();
  const envelope = result?.quote ?? null;
  const display = mergeLiveTrade(envelope?.data ?? null, trades[symbol.symbol]);
  const currency = envelope?.data.currency ?? symbol.currency;
  const spark = (insight?.sparkline ?? []).map(Number);

  return (
    <tr>
      <td>
        <Link href={`/stock/${encodeURIComponent(symbol.symbol)}`} className="font-medium text-primary hover:text-accent">
          {symbol.display_symbol}
        </Link>
      </td>
      <td className="max-w-56 truncate text-secondary max-sm:hidden" title={symbol.description}>
        {symbol.description}
      </td>
      <td className="max-w-40 truncate text-xs text-secondary max-lg:hidden" title={insight?.industry ?? undefined}>
        {insight?.industry ?? <span className="text-muted">—</span>}
      </td>
      <td className="max-md:hidden">
        <Sparkline values={spark} label={`${symbol.display_symbol} last-month trend`} />
      </td>
      {result === undefined ? (
        <>
          <td className="num"><Skeleton className="ml-auto h-3.5 w-16" /></td>
          <td className="num"><Skeleton className="ml-auto h-3.5 w-14" /></td>
        </>
      ) : display ? (
        <>
          <td className="num text-primary">
            <PriceTick value={display.price}>{formatPrice(display.price, currency)}</PriceTick>
            {symbol.quote_delay_min !== null && (
              <span className="ml-1 text-2xs text-muted" title={`Delayed up to ${symbol.quote_delay_min} minutes`}>
                delayed
              </span>
            )}
            {envelope?.stale && (
              <span className="ml-1 align-middle">
                <StaleBadge asOf={envelope.as_of} stale />
              </span>
            )}
          </td>
          <td className="num">
            <ChangeText changePct={display.changePct} />
          </td>
        </>
      ) : (
        <td colSpan={2} className="num text-xs text-muted" title={symbol.price_note ?? undefined}>
          {QUOTE_ERROR_TEXT[result?.error ?? "provider_error"]}
          {symbol.price_note && <span className="sr-only">: {symbol.price_note}</span>}
        </td>
      )}
      <td className="num max-lg:hidden">
        {insight?.market_cap != null ? (
          formatCompact(insight.market_cap, currency)
        ) : (
          <span className="text-muted">—</span>
        )}
      </td>
      <td className="num">
        <SignalCell label={insight?.signal_label ?? null} score={insight?.signal_score ?? null} />
      </td>
      <td className="num">
        <button
          type="button"
          disabled={busy}
          onClick={() => onRemove(symbol.symbol)}
          aria-label={`Remove ${symbol.display_symbol}`}
          className="rounded-sm px-1.5 text-xs text-secondary hover:text-down disabled:opacity-50"
        >
          Remove
        </button>
      </td>
    </tr>
  );
}

function NameForm({
  label,
  placeholder,
  submitLabel,
  initial = "",
  disabled,
  onSubmit,
}: {
  label: string;
  placeholder: string;
  submitLabel: string;
  initial?: string;
  disabled: boolean;
  onSubmit: (name: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(initial);
  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="btn"
      >
        {label}
      </button>
    );
  }
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    await onSubmit(name);
    setOpen(false);
  };
  return (
    <form onSubmit={submit} className="flex items-center gap-1">
      <input
        autoFocus
        aria-label={label}
        value={name}
        maxLength={60}
        placeholder={placeholder}
        onChange={(event) => setName(event.target.value)}
        onKeyDown={(event) => event.key === "Escape" && setOpen(false)}
        className="input w-36 py-0.5 text-xs"
      />
      <button type="submit" disabled={disabled} className="btn btn-primary">
        {submitLabel}
      </button>
      <button type="button" onClick={() => setOpen(false)} className="px-1 text-xs text-secondary hover:text-primary">
        Cancel
      </button>
    </form>
  );
}
