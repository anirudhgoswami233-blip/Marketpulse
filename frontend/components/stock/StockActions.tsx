"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type FormEvent } from "react";

import { toApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatMoney, formatNumber, formatPrice } from "@/lib/format";
import { useAuthedQuery } from "@/lib/useAuthedQuery";
import type { Alert, AlertKind, OrderSide, SymbolInfo, Trade, Watchlist } from "@/types/api";

const QUANTITY_PATTERN = /^\d+(\.\d{1,6})?$/;

/** "Add to watchlist" and the paper-trading panel for a stock page. */
export function StockActions({ info, price, currency }: { info: SymbolInfo; price: string | null; currency: string | null }) {
  const { status } = useAuth();
  const pathname = usePathname();
  if (status === "loading") return null;
  if (status === "anonymous") {
    return (
      <p className="text-xs text-secondary">
        <Link href={`/login?next=${encodeURIComponent(pathname ?? "/")}`} className="text-accent hover:underline">
          Sign in
        </Link>{" "}
        to add {info.display_symbol} to a watchlist{info.tradable ? " or practise trading it" : ""}.
      </p>
    );
  }
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-start gap-3">
        <AddToWatchlist info={info} />
        {info.tradable ? (
          <TradePanel info={info} price={price} currency={currency ?? info.currency ?? "USD"} />
        ) : (
          info.trade_note &&
          info.trade_note !== info.price_note && (
            <p className="notice max-w-sm text-xs">
              <span className="font-medium text-primary">No paper trading: </span>
              {info.trade_note}
            </p>
          )
        )}
        <AlertPanel info={info} />
      </div>
      {info.price_note && <NoPriceNote note={info.price_note} />}
    </div>
  );
}

/** Shown wherever actions are offered for a symbol we can't price, so the empty price isn't a surprise. */
export function NoPriceNote({ note }: { note: string }) {
  return (
    <p className="notice max-w-xl text-xs" role="note">
      {note} You can still add it to a watchlist to keep it in view; its row will say the price isn&apos;t available.
    </p>
  );
}

function AddToWatchlist({ info }: { info: SymbolInfo }) {
  const { authRequest } = useAuth();
  const { state, mutate } = useAuthedQuery<Watchlist[]>("/api/v1/watchlists");
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  if (state.kind !== "ready") return null;
  const lists = state.data;
  if (lists.length === 0) {
    return (
      <Link href="/watchlists" className="btn">
        Create a watchlist
      </Link>
    );
  }

  const add = async (watchlist: Watchlist) => {
    setMessage(null);
    try {
      const updated = await authRequest<Watchlist>(`/api/v1/watchlists/${watchlist.id}/items`, {
        method: "POST",
        json: { symbol: info.symbol },
      });
      mutate(lists.map((w) => (w.id === updated.id ? updated : w)));
      setMessage({ tone: "ok", text: `Added to ${watchlist.name}.` });
    } catch (error) {
      setMessage({ tone: "error", text: toApiError(error).message });
    }
  };

  return (
    <div className="space-y-1">
      <label className="flex items-center gap-2 text-xs text-secondary">
        <span>Add to</span>
        <select
          aria-label={`Add ${info.display_symbol} to a watchlist`}
          value=""
          onChange={(event) => {
            const target = lists.find((w) => String(w.id) === event.target.value);
            if (target) void add(target);
          }}
          className="input w-auto py-0.5 text-xs"
        >
          <option value="" disabled>
            Choose a watchlist…
          </option>
          {lists.map((w) => {
            const has = w.symbols.some((s) => s.symbol === info.symbol);
            return (
              <option key={w.id} value={w.id} disabled={has}>
                {w.name}
                {has ? " ✓" : ""}
              </option>
            );
          })}
        </select>
      </label>
      {message && (
        <p role={message.tone === "error" ? "alert" : "status"} className={`text-xs ${message.tone === "ok" ? "text-up" : "text-down"}`}>
          {message.text}
        </p>
      )}
    </div>
  );
}

const ALERT_KINDS: { value: AlertKind; label: string; price: boolean; usOnly: boolean }[] = [
  { value: "price_above", label: "Price rises above", price: true, usOnly: false },
  { value: "price_below", label: "Price falls below", price: true, usOnly: false },
  { value: "signal_bullish", label: "Signal turns Bullish", price: false, usOnly: true },
  { value: "signal_bearish", label: "Signal turns Bearish", price: false, usOnly: true },
];

/** Inline "Set alert" for the current symbol: only offers the alert kinds this symbol supports. */
function AlertPanel({ info }: { info: SymbolInfo }) {
  const { authRequest } = useAuth();
  const [open, setOpen] = useState(false);
  const kinds = ALERT_KINDS.filter((k) => (k.price ? info.price_available : info.exchange === "US"));
  const [kind, setKind] = useState<AlertKind>(kinds[0]?.value ?? "price_above");
  const [threshold, setThreshold] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  if (kinds.length === 0) return null;
  const isPrice = ALERT_KINDS.find((k) => k.value === kind)?.price ?? false;

  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} className="btn">
        Set alert
      </button>
    );
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      await authRequest<Alert>("/api/v1/alerts", {
        method: "POST",
        json: { symbol: info.symbol, kind, threshold: isPrice && threshold ? threshold : null },
      });
      setMessage({ tone: "ok", text: "Alert set." });
      setThreshold("");
    } catch (err) {
      setMessage({ tone: "error", text: toApiError(err).message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section
      aria-label={`Set an alert for ${info.display_symbol}`}
      className="w-full max-w-sm rounded-md border border-border bg-surface p-3"
    >
      <div className="mb-2 flex items-center justify-between">
        <h2 className="section-label">Alert · {info.display_symbol}</h2>
        <button
          type="button"
          onClick={() => setOpen(false)}
          className="text-xs text-secondary hover:text-primary"
        >
          Close
        </button>
      </div>
      <form onSubmit={submit} className="space-y-2">
        <div className="flex flex-wrap gap-2">
          <select
            value={kind}
            onChange={(event) => setKind(event.target.value as AlertKind)}
            aria-label="Alert type"
            className="input w-auto text-xs"
          >
            {kinds.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
          {isPrice && (
            <input
              type="number"
              step="any"
              min="0"
              value={threshold}
              onChange={(event) => setThreshold(event.target.value)}
              placeholder="Price"
              aria-label="Threshold price"
              required
              className="input w-24 text-xs"
            />
          )}
          <button type="submit" disabled={busy} className="btn btn-primary">
            {busy ? "Setting…" : "Set"}
          </button>
        </div>
        {message && (
          <p
            role={message.tone === "error" ? "alert" : "status"}
            className={`text-xs ${message.tone === "ok" ? "text-up" : "text-down"}`}
          >
            {message.text}
            {message.tone === "ok" && (
              <>
                {" "}
                <Link href="/alerts" className="text-accent hover:underline">
                  Manage alerts
                </Link>
              </>
            )}
          </p>
        )}
        <p className="text-2xs text-muted">We check about every 15 minutes. Not financial advice.</p>
      </form>
    </section>
  );
}

type Step = { kind: "edit" } | { kind: "review" } | { kind: "submitting" } | { kind: "filled"; trade: Trade };

export function TradePanel({ info, price, currency }: { info: SymbolInfo; price: string | null; currency: string }) {
  const { authRequest } = useAuth();
  const [open, setOpen] = useState(false);
  const [side, setSide] = useState<OrderSide>("buy");
  const [quantity, setQuantity] = useState("");
  const [step, setStep] = useState<Step>({ kind: "edit" });
  const [error, setError] = useState<string | null>(null);

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="btn btn-primary"
      >
        Trade (paper)
      </button>
    );
  }

  const valid = QUANTITY_PATTERN.test(quantity) && Number(quantity) > 0;
  const estimate = valid && price ? Number(quantity) * Number(price) : null;

  const review = (event: FormEvent) => {
    event.preventDefault();
    if (!valid) {
      setError("Enter a quantity greater than zero (up to 6 decimal places).");
      return;
    }
    setError(null);
    setStep({ kind: "review" });
  };

  const submit = async () => {
    setStep({ kind: "submitting" });
    try {
      const trade = await authRequest<Trade>("/api/v1/portfolio/orders", {
        method: "POST",
        json: { symbol: info.symbol, side, quantity },
      });
      setStep({ kind: "filled", trade });
      setQuantity("");
    } catch (err) {
      setError(toApiError(err).message);
      setStep({ kind: "edit" });
    }
  };

  return (
    <section aria-label={`Paper trade ${info.display_symbol}`} className="w-full max-w-sm rounded-md border border-border bg-surface p-3">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="section-label">Paper trade {info.display_symbol}</h2>
        <button type="button" onClick={() => setOpen(false)} className="text-xs text-secondary hover:text-primary">
          Close
        </button>
      </div>

      {step.kind === "filled" ? (
        <div role="status" className="space-y-2 text-sm">
          <p className="text-primary">
            {step.trade.side === "buy" ? "Bought" : "Sold"} {formatNumber(step.trade.quantity, 6)} {step.trade.display_symbol} at{" "}
            {formatPrice(step.trade.price, step.trade.currency)} ({formatMoney(step.trade.notional, step.trade.currency)}).
          </p>
          <div className="flex gap-3 text-xs">
            <Link href="/portfolio" className="text-accent hover:underline">
              View portfolio
            </Link>
            <button type="button" onClick={() => setStep({ kind: "edit" })} className="text-secondary hover:text-primary">
              Place another order
            </button>
          </div>
        </div>
      ) : step.kind === "edit" ? (
        <form onSubmit={review} className="space-y-3" noValidate>
          <div role="radiogroup" aria-label="Order side" className="grid grid-cols-2 gap-1">
            {(["buy", "sell"] as const).map((s) => (
              <button
                key={s}
                type="button"
                role="radio"
                aria-checked={side === s}
                onClick={() => setSide(s)}
                className={`tab capitalize ${side === s ? "" : "border-border"}`}
              >
                {s}
              </button>
            ))}
          </div>
          <label className="block space-y-1 text-xs">
            <span className="text-secondary">Quantity (shares)</span>
            <input
              inputMode="decimal"
              autoComplete="off"
              value={quantity}
              onChange={(event) => setQuantity(event.target.value.trim())}
              className="input"
            />
          </label>
          <p className="text-xs text-muted">
            {estimate !== null ? <>Estimated {side === "buy" ? "cost" : "proceeds"}: {formatMoney(estimate, currency)}</> : "Market order at the current price."}
          </p>
          {error && (
            <p role="alert" className="text-xs text-down">
              {error}
            </p>
          )}
          <button type="submit" className="btn btn-primary w-full">
            Review order
          </button>
        </form>
      ) : (
        <div className="space-y-3 text-sm">
          <p className="text-primary">
            {side === "buy" ? "Buy" : "Sell"} {formatNumber(quantity, 6)} {info.display_symbol}
            {estimate !== null && <> for about {formatMoney(estimate, currency)}</>}.
          </p>
          <p className="text-xs text-muted">The final price is set when the order fills. Virtual money only.</p>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setStep({ kind: "edit" })}
              disabled={step.kind === "submitting"}
              className="btn flex-1"
            >
              Back
            </button>
            <button
              type="button"
              onClick={submit}
              disabled={step.kind === "submitting"}
              className="btn btn-primary flex-1"
            >
              {step.kind === "submitting" ? "Placing…" : `Confirm ${side}`}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
