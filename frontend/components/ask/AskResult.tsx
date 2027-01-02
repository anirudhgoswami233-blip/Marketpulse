import type { ReactNode } from "react";

import { LocalTime } from "@/components/ui/status";
import { formatDate } from "@/lib/format";
import type { AskAnswer, AskStock } from "@/types/api";

/** The facts, with the AI's sentences above them if there are any. All of it is plain text, never HTML or links. */
export function AskResult({ answer, candidate }: { answer: AskAnswer; candidate: (stock: AskStock) => ReactNode }) {
  return (
    <div className="space-y-3 text-[13px]">
      {answer.answer.length > 0 && (
        <section aria-label="Answer" className="space-y-1.5">
          {answer.answer.map((sentence, i) => (
            <p key={i} className="text-sm text-primary">
              {sentence.text}{" "}
              <span className="tabular text-xs text-muted">{sentence.facts.map((n) => `[${n}]`).join(" ")}</span>
            </p>
          ))}
          <p className="text-xs text-muted">
            Written by an AI ({answer.written_by}) from the numbered facts below, and checked against them. It can still
            be wrong, so read the facts.
          </p>
        </section>
      )}

      {answer.note && <p className="notice">{answer.note}</p>}

      {answer.candidates.length > 0 && (
        <ul className="flex flex-wrap gap-1.5" aria-label="Stocks you may mean">
          {answer.candidates.map((stock) => (
            <li key={`${stock.symbol}-${stock.exchange}`}>{candidate(stock)}</li>
          ))}
        </ul>
      )}

      {answer.facts.length > 0 && (
        <section aria-label="Facts">
          <h3 className="section-label mb-1">
            Facts{answer.stock && ` about ${answer.stock.display_symbol}`}
          </h3>
          <ol className="divide-y divide-border border-y border-border">
            {answer.facts.map((fact) => (
              <li key={fact.number} className="flex gap-2 py-1.5">
                <span className="tabular w-7 shrink-0 text-xs leading-5 text-muted">[{fact.number}]</span>
                <div className="min-w-0">
                  <p className="tabular break-words text-primary">{fact.text}</p>
                  <p className="text-xs text-muted">
                    {fact.source} ·{" "}
                    {fact.topic === "backtest" ? (
                      // The test has a date but no time of day.
                      <>test run on {formatDate(fact.as_of.slice(0, 10))}</>
                    ) : (
                      <>
                        data as of <LocalTime iso={fact.as_of} withDate />
                      </>
                    )}
                    {fact.stale && " · newer data is temporarily unavailable"}
                  </p>
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}

      {answer.missing.length > 0 && answer.facts.length > 0 && (
        <p className="text-secondary">Not available for this stock right now: {answer.missing.join(", ")}.</p>
      )}
      <p className="text-xs text-muted">{answer.disclaimer}</p>
    </div>
  );
}
