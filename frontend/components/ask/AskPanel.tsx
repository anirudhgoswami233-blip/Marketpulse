"use client";

import Link from "next/link";
import { useId, useRef, useState, type FormEvent } from "react";

import { AskResult } from "@/components/ask/AskResult";
import { RequireAuth } from "@/components/auth/RequireAuth";
import { SearchBox } from "@/components/search/SearchBox";
import { SkeletonBlock } from "@/components/ui/primitives";
import { ErrorState } from "@/components/ui/status";
import { toApiError, type ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAuthedQuery } from "@/lib/useAuthedQuery";
import type { AskAnswer, AskStatus, AskStock } from "@/types/api";

const MAX_LENGTH = 300;
const STOCK_EXAMPLES = ["What is the price today?", "How were the last earnings?", "What does the signal say?"];
const PAGE_EXAMPLES = ["What is the price of AAPL?", "How were MSFT's last earnings?", "How did your signal rules do in the backtest?"];

type ChosenStock = Pick<AskStock, "symbol" | "display_symbol" | "exchange">;

/** A question box. With `stock` it's fixed to that stock (its own page); without, the visitor can pick one. */
export function AskPanel({ stock }: { stock?: ChosenStock }) {
  return (
    <RequireAuth what="answers" title="Sign in to ask a question">
      <AskForm fixed={stock} />
    </RequireAuth>
  );
}

function AskForm({ fixed }: { fixed?: ChosenStock }) {
  const { authRequest } = useAuth();
  // Loaded before anyone can ask: it says whether, and when, a question leaves this site.
  const { state: status, reload } = useAuthedQuery<AskStatus>("/api/v1/ask");
  const [picked, setPicked] = useState<ChosenStock | null>(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<AskAnswer | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [asking, setAsking] = useState(false);
  const inFlight = useRef(false);
  const inputId = useId();
  const noteId = useId();

  if (status.kind === "loading") return <SkeletonBlock lines={3} label="Loading the question box" />;
  if (status.kind === "error") {
    return <ErrorState message={status.error.message} reference={status.error.reference} onRetry={reload} />;
  }

  const stock = fixed ?? picked;

  const ask = async (text: string, about: ChosenStock | null) => {
    if (!text.trim() || inFlight.current) return;
    inFlight.current = true;
    setAsking(true);
    setError(null);
    setAnswer(null);
    try {
      setAnswer(
        await authRequest<AskAnswer>("/api/v1/ask", {
          method: "POST",
          json: { question: text, symbol: about?.symbol ?? null, exchange: about?.exchange ?? null },
        }),
      );
    } catch (reason) {
      setError(toApiError(reason));
    } finally {
      inFlight.current = false;
      setAsking(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void ask(question, stock);
  };

  return (
    <div className="space-y-3">
      <form onSubmit={submit} className="space-y-2">
        {!fixed &&
          (picked ? (
            <div className="flex items-center gap-2 text-[13px]">
              <span className="text-secondary">About</span>
              <span className="badge">{picked.display_symbol}</span>
              <button type="button" onClick={() => setPicked(null)} className="text-xs text-secondary hover:text-primary">
                Remove
              </button>
            </div>
          ) : (
            <SearchBox onSelect={setPicked} placeholder="Choose a stock (optional)…" label="Stock to ask about" />
          ))}
        <label htmlFor={inputId} className="block text-[13px] font-medium text-primary">
          Your question
        </label>
        <div className="flex flex-wrap gap-2">
          <input
            id={inputId}
            type="text"
            value={question}
            maxLength={MAX_LENGTH}
            autoComplete="off"
            aria-describedby={noteId}
            placeholder={(fixed ? STOCK_EXAMPLES : PAGE_EXAMPLES)[0]}
            onChange={(event) => setQuestion(event.target.value)}
            className="input min-w-0 flex-1 basis-56"
          />
          <button type="submit" disabled={asking || !question.trim()} className="btn btn-primary">
            {asking ? "Looking…" : "Ask"}
          </button>
        </div>
        <p id={noteId} className="text-xs text-secondary">
          <PrivacyNote status={status.data} remaining={answer ? answer.remaining : status.data.remaining} />
        </p>
        {!question && !answer && (
          <ul className="flex flex-wrap gap-1.5" aria-label="Example questions">
            {(fixed ? STOCK_EXAMPLES : PAGE_EXAMPLES).map((example) => (
              <li key={example}>
                <button type="button" className="btn" onClick={() => setQuestion(example)}>
                  {example}
                </button>
              </li>
            ))}
          </ul>
        )}
      </form>

      <div aria-live="polite">
        {asking && <SkeletonBlock lines={4} label="Looking up the facts" />}
        {error && <ErrorState message={error.message} reference={error.reference} retryable={error.retryable} onRetry={() => void ask(question, stock)} />}
        {answer && (
          <AskResult
            answer={answer}
            candidate={(item) =>
              fixed ? (
                <Link href={`/stock/${encodeURIComponent(item.symbol)}`} className="btn">
                  <CandidateName stock={item} />
                </Link>
              ) : (
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setPicked(item);
                    void ask(question, item);
                  }}
                >
                  <CandidateName stock={item} />
                </button>
              )
            }
          />
        )}
      </div>
    </div>
  );
}

function CandidateName({ stock }: { stock: AskStock }) {
  return (
    <>
      <span className="font-semibold">{stock.display_symbol}</span>&nbsp;
      <span className="max-w-48 truncate font-normal">{stock.description}</span>
    </>
  );
}

/** Says where a question goes. While AI answers are off this doesn't mention them. */
function PrivacyNote({ status, remaining }: { status: AskStatus; remaining: number | null }) {
  if (!status.provider) return <>We look up the facts ourselves and don&apos;t keep your question.</>;
  return (
    <>
      Questions about our {status.topics.join(", ")} go to {status.provider}, an outside AI provider, which writes the
      answer. Don&apos;t include personal details. Other questions stay with us and get facts only. We don&apos;t keep
      your question.
      {remaining !== null && ` AI answers left today: ${remaining} of ${status.daily_limit}.`}
    </>
  );
}
