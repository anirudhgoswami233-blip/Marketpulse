"use client";

import { useState, type FormEvent } from "react";

import { SearchBox } from "@/components/search/SearchBox";
import { Card, EmptyState, SkeletonBlock } from "@/components/ui/primitives";
import { ErrorState, LocalTime } from "@/components/ui/status";
import { toApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAuthedQuery } from "@/lib/useAuthedQuery";
import type { Alert, AlertEvent, AlertKind, SymbolInfo, User } from "@/types/api";

const KIND_LABEL: Record<AlertKind, string> = {
  price_above: "Price rises above",
  price_below: "Price falls below",
  signal_bullish: "Signal turns Bullish",
  signal_bearish: "Signal turns Bearish",
};
const PRICE_KINDS: AlertKind[] = ["price_above", "price_below"];

function describe(a: Alert): string {
  const base = KIND_LABEL[a.kind];
  return PRICE_KINDS.includes(a.kind) && a.threshold !== null ? `${base} ${a.threshold}` : base;
}

export function AlertsView() {
  const { authRequest, user, updateUser } = useAuth();
  const { state, reload } = useAuthedQuery<Alert[]>("/api/v1/alerts");
  const events = useAuthedQuery<AlertEvent[]>("/api/v1/alerts/events");

  const [selected, setSelected] = useState<SymbolInfo | null>(null);
  const [kind, setKind] = useState<AlertKind>("price_above");
  const [threshold, setThreshold] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isPrice = PRICE_KINDS.includes(kind);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!selected) return;
    setError(null);
    setBusy(true);
    try {
      await authRequest<Alert>("/api/v1/alerts", {
        method: "POST",
        json: {
          symbol: selected.symbol,
          kind,
          threshold: isPrice && threshold ? threshold : null,
        },
      });
      setSelected(null);
      setThreshold("");
      reload();
    } catch (err) {
      setError(toApiError(err).text);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: number) => {
    setError(null);
    try {
      await authRequest(`/api/v1/alerts/${id}`, { method: "DELETE" });
      reload();
    } catch (err) {
      setError(toApiError(err).text);
    }
  };

  const toggleEmail = async (enabled: boolean) => {
    setError(null);
    try {
      updateUser(
        await authRequest<User>("/api/v1/auth/me", {
          method: "PATCH",
          json: { alert_email_enabled: enabled },
        }),
      );
    } catch (err) {
      setError(toApiError(err).text);
    }
  };

  return (
    <div className="grid items-start gap-3 lg:grid-cols-[1fr_1fr]">
      <div className="space-y-3">
        <Card title="New alert">
          <form onSubmit={submit} className="space-y-2">
            {selected ? (
              <div className="flex items-center gap-2 text-[13px]">
                <span className="badge">{selected.display_symbol}</span>
                <span className="min-w-0 flex-1 truncate text-secondary">{selected.description}</span>
                <button
                  type="button"
                  onClick={() => setSelected(null)}
                  className="text-xs text-secondary hover:text-primary"
                >
                  Change
                </button>
              </div>
            ) : (
              <SearchBox
                onSelect={setSelected}
                placeholder="Search a symbol to alert on…"
                label="Symbol for the alert"
              />
            )}
            <div className="flex flex-wrap gap-2">
              <select
                className="input"
                value={kind}
                onChange={(e) => setKind(e.target.value as AlertKind)}
                aria-label="Alert type"
              >
                {(Object.keys(KIND_LABEL) as AlertKind[]).map((k) => (
                  <option key={k} value={k}>
                    {KIND_LABEL[k]}
                  </option>
                ))}
              </select>
              {isPrice && (
                <input
                  className="input w-28"
                  type="number"
                  step="any"
                  min="0"
                  placeholder="Price"
                  value={threshold}
                  onChange={(e) => setThreshold(e.target.value)}
                  aria-label="Threshold price"
                  required
                />
              )}
              <button type="submit" className="btn btn-primary" disabled={busy || !selected}>
                {busy ? "Adding…" : "Add"}
              </button>
            </div>
            {error && (
              <p role="alert" className="notice text-down">
                {error}
              </p>
            )}
            <p className="text-2xs text-muted">
              Signal alerts cover US-listed stocks. We check about every 30 minutes; each alert fires once per
              crossing. Educational information, not financial advice.
            </p>
          </form>
          {user && (
            <label className="mt-2 flex items-start gap-2 border-t border-border pt-2 text-[13px]">
              <input
                type="checkbox"
                checked={user.alert_email_enabled}
                onChange={(e) => void toggleEmail(e.target.checked)}
                className="mt-0.5"
                aria-label="Email me when alerts trigger"
              />
              <span className="text-secondary">
                Email me when alerts trigger
                <span className="block text-2xs text-muted">
                  Sent only if this server has email configured. One unsubscribe stops all MarketPulse emails.
                </span>
              </span>
            </label>
          )}
        </Card>

        <Card title="Your alerts" flush>
          {state.kind === "loading" ? (
            <div className="p-3">
              <SkeletonBlock lines={4} label="Loading alerts" />
            </div>
          ) : state.kind === "error" ? (
            <div className="p-3">
              <ErrorState message={state.error.message} retryable={state.error.retryable} reference={state.error.reference} onRetry={reload} />
            </div>
          ) : state.data.length === 0 ? (
            <EmptyState title="No alerts yet">Add one on the left to get notified.</EmptyState>
          ) : (
            <ul className="divide-y divide-border">
              {state.data.map((a) => (
                <li key={a.id} className="flex items-center justify-between gap-2 px-3 py-2">
                  <div className="min-w-0">
                    <p className="text-[13px] font-medium text-primary">
                      {a.display_symbol} <span className="tabular text-secondary">· {describe(a)}</span>
                    </p>
                    <p className="text-2xs text-muted">
                      {a.last_fired_at ? (
                        <>
                          Last fired <LocalTime iso={a.last_fired_at} withDate />
                        </>
                      ) : (
                        "Watching"
                      )}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => remove(a.id)}
                    className="rounded-sm px-1.5 text-xs text-secondary hover:text-down"
                    aria-label={`Delete alert for ${a.display_symbol}`}
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Card title="Recent triggers" flush>
        {events.state.kind === "loading" ? (
          <div className="p-3">
            <SkeletonBlock lines={4} label="Loading triggers" />
          </div>
        ) : events.state.kind === "error" ? (
          <div className="p-3">
            <ErrorState
              message={events.state.error.message}
              retryable={events.state.error.retryable}
              reference={events.state.error.reference}
              onRetry={events.reload}
            />
          </div>
        ) : events.state.data.length === 0 ? (
          <EmptyState title="Nothing has triggered yet">Fired alerts will show up here.</EmptyState>
        ) : (
          <ul className="divide-y divide-border">
            {events.state.data.map((e) => (
              <li key={e.id} className="px-3 py-2">
                <p className="text-[13px] text-primary">{e.message}</p>
                <p className="text-2xs text-muted">
                  <LocalTime iso={e.created_at} withDate />
                </p>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
