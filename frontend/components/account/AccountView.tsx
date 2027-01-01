"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent, type ReactNode } from "react";

import { Card } from "@/components/ui/primitives";
import { toApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const MIN_PASSWORD_LENGTH = 8;
/** The backend checks the same word. */
const DELETE_CONFIRMATION = "DELETE";

type Message = { tone: "ok" | "error"; text: string } | null;

/** Runs one action at a time and keeps its result message. */
function useAction() {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message>(null);
  const run = async (action: () => Promise<string | void>) => {
    setBusy(true);
    setMessage(null);
    try {
      const done = await action();
      if (done) setMessage({ tone: "ok", text: done });
    } catch (error) {
      setMessage({ tone: "error", text: toApiError(error).text });
    } finally {
      setBusy(false);
    }
  };
  return { busy, message, setMessage, run };
}

function Result({ message }: { message: Message }) {
  if (!message) return null;
  return (
    <p role={message.tone === "error" ? "alert" : "status"} className={`notice ${message.tone === "ok" ? "text-up" : "text-down"}`}>
      {message.text}
    </p>
  );
}

/** Tells password managers which account the password fields below belong to. */
function AccountEmail({ email }: { email: string }) {
  return <input type="email" name="username" autoComplete="username" value={email} readOnly hidden />;
}

function PasswordField({
  name,
  label,
  autoComplete,
  hint,
}: {
  name: string;
  label: string;
  autoComplete: "current-password" | "new-password";
  hint?: ReactNode;
}) {
  const id = useId();
  return (
    <div className="space-y-1 text-[13px]">
      <label htmlFor={id} className="block text-secondary">
        {label}
      </label>
      <input
        id={id}
        name={name}
        type="password"
        required
        maxLength={128}
        autoComplete={autoComplete}
        aria-describedby={hint ? `${id}-hint` : undefined}
        className="input"
      />
      {hint && (
        <p id={`${id}-hint`} className="text-xs text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

export function AccountView() {
  const { user } = useAuth();
  if (!user) return null;
  return (
    <>
      <ChangePassword email={user.email} />
      <SignOutEverywhere />
      <DownloadData />
      <DeleteAccount email={user.email} />
    </>
  );
}

function ChangePassword({ email }: { email: string }) {
  const { changePassword } = useAuth();
  const { busy, message, setMessage, run } = useAction();

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    const current = String(form.get("current") ?? "");
    const next = String(form.get("new") ?? "");
    let problem: string | null = null;
    if (!current) problem = "Enter your current password.";
    else if (next.length < MIN_PASSWORD_LENGTH) problem = `Your new password needs at least ${MIN_PASSWORD_LENGTH} characters.`;
    else if (next === current) problem = "Choose a password that's different from your current one.";
    else if (next !== String(form.get("repeat") ?? "")) problem = "The new passwords don't match.";
    if (problem) {
      setMessage({ tone: "error", text: problem });
      return;
    }
    void run(async () => {
      await changePassword(current, next);
      element.reset();
      return "Password changed. Your other devices are signed out.";
    });
  };

  return (
    <Card title="Change password">
      <form onSubmit={onSubmit} className="space-y-2.5" noValidate>
        <AccountEmail email={email} />
        <PasswordField name="current" label="Current password" autoComplete="current-password" />
        <PasswordField
          name="new"
          label="New password"
          autoComplete="new-password"
          hint={`At least ${MIN_PASSWORD_LENGTH} characters, and different from your current one.`}
        />
        <PasswordField name="repeat" label="Repeat new password" autoComplete="new-password" />
        <p className="text-[13px] text-secondary">You stay signed in here. Every other device is signed out.</p>
        <Result message={message} />
        <button type="submit" disabled={busy} className="btn btn-md btn-primary">
          {busy ? "Changing…" : "Change password"}
        </button>
      </form>
    </Card>
  );
}

function SignOutEverywhere() {
  const { signOutEverywhere } = useAuth();
  const router = useRouter();
  const { busy, message, run } = useAction();
  return (
    <Card title="Sign out everywhere">
      <div className="space-y-2.5">
        <p className="text-[13px] text-secondary">
          Signs you out on every device, including this one. Use it if you left yourself signed in somewhere.
        </p>
        <Result message={message} />
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void run(async () => {
              await signOutEverywhere();
              router.push("/");
            })
          }
          className="btn btn-md"
        >
          {busy ? "Signing out…" : "Sign out everywhere"}
        </button>
      </div>
    </Card>
  );
}

function saveFile(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  // Some browsers start reading the file only after the click has been handled.
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

function DownloadData() {
  const { authRequest } = useAuth();
  const { busy, message, run } = useAction();
  return (
    <Card title="Download my data">
      <div className="space-y-2.5">
        <p className="text-[13px] text-secondary">
          A JSON file with your profile and settings, watchlists, paper portfolio, trades, alerts, briefs and session
          dates. It never includes your password or anything that could sign someone in.
        </p>
        <Result message={message} />
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void run(async () => {
              const data = await authRequest<unknown>("/api/v1/auth/export", { cache: "no-store" });
              saveFile("marketpulse-data.json", JSON.stringify(data, null, 2));
              return "Your download has started.";
            })
          }
          className="btn btn-md"
        >
          {busy ? "Preparing…" : "Download my data"}
        </button>
      </div>
    </Card>
  );
}

function DeleteAccount({ email }: { email: string }) {
  const { deleteAccount } = useAuth();
  const router = useRouter();
  const { busy, message, setMessage, run } = useAction();
  const [confirmation, setConfirmation] = useState("");
  const confirmationId = useId();

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const password = String(new FormData(event.currentTarget).get("password") ?? "");
    if (!password) {
      setMessage({ tone: "error", text: "Enter your password." });
      return;
    }
    if (confirmation.trim() !== DELETE_CONFIRMATION) {
      setMessage({ tone: "error", text: `Type ${DELETE_CONFIRMATION} in capitals to confirm.` });
      return;
    }
    void run(async () => {
      await deleteAccount(password, confirmation.trim());
      router.push("/");
    });
  };

  return (
    <Card title="Delete my account" className="border-down">
      <form onSubmit={onSubmit} className="space-y-2.5" noValidate>
        <div className="space-y-1.5 text-[13px] text-secondary">
          <p className="font-medium text-primary">This is permanent. We can&apos;t undo it or bring your data back.</p>
          <p>
            It deletes your profile, watchlists, paper portfolio and trades, alerts and briefs, and signs you out
            everywhere. Download your data first if you want a copy.
          </p>
          <p>
            Your data leaves our live database right away. Copies in our database host&apos;s backups go when those
            backups expire.
          </p>
        </div>
        <AccountEmail email={email} />
        <PasswordField name="password" label="Your password" autoComplete="current-password" />
        <div className="space-y-1 text-[13px]">
          <label htmlFor={confirmationId} className="block text-secondary">
            Type {DELETE_CONFIRMATION} to confirm
          </label>
          <input
            id={confirmationId}
            value={confirmation}
            onChange={(event) => setConfirmation(event.target.value)}
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            className="input"
          />
        </div>
        <Result message={message} />
        <button type="submit" disabled={busy} className="btn btn-md btn-danger-solid">
          {busy ? "Deleting…" : "Delete my account"}
        </button>
      </form>
    </Card>
  );
}
