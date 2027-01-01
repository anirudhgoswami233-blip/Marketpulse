import { AlertsView } from "@/components/alerts/AlertsView";
import { RequireAuth } from "@/components/auth/RequireAuth";
import { PageHeader } from "@/components/ui/primitives";

export const metadata = { title: "Alerts" };

export default function AlertsPage() {
  return (
    <div className="space-y-3">
      <PageHeader title="Alerts">
        Get notified when a stock crosses a price you set or its technical signal flips.
      </PageHeader>
      <RequireAuth what="alerts">
        <AlertsView />
      </RequireAuth>
    </div>
  );
}
