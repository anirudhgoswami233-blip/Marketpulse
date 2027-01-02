import { AskPanel } from "@/components/ask/AskPanel";
import { Card, PageHeader } from "@/components/ui/primitives";

export const metadata = { title: "Ask" };

export default function AskPage() {
  return (
    <div className="max-w-3xl space-y-3">
      <PageHeader title="Ask MarketPulse">
        Ask about a stock&apos;s price, key figures, signal, headlines or earnings, or how our signal rules did in their
        backtest. You get the facts, each with its source and time. We don&apos;t give advice or predict prices.
      </PageHeader>
      <Card>
        <AskPanel />
      </Card>
    </div>
  );
}
