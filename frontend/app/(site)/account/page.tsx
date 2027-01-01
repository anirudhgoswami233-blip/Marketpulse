import { AccountView } from "@/components/account/AccountView";
import { RequireAuth } from "@/components/auth/RequireAuth";
import { PageHeader } from "@/components/ui/primitives";

export const metadata = { title: "Account" };

export default function AccountPage() {
  return (
    <div className="mx-auto max-w-2xl space-y-3">
      <PageHeader title="Account">Your password, your sessions and your data.</PageHeader>
      <RequireAuth what="account settings">
        <AccountView />
      </RequireAuth>
    </div>
  );
}
