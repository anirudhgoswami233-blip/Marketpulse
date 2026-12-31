import Link from "next/link";

// About engine v1. Review this text when ENGINE_VERSION changes in backend/app/signals/engine.py.
export const BACKTEST_NOTICE =
  "In our 2014-2025 backtest, these rules did worse than simply holding the same stocks.";

export function BacktestNotice() {
  return (
    <p className="notice">
      {BACKTEST_NOTICE}{" "}
      <Link href="/backtest" className="text-accent underline">
        See the full result
      </Link>
    </p>
  );
}
