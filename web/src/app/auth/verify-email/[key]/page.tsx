"use client";

import { AlertTriangle, CheckCircle2, Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { AuthError, primeCsrf, resendVerification, verifyEmail } from "@/lib/api/auth";

/**
 * Redeems the key from a confirmation email.
 *
 * Verification is mandatory (PRD section 23), so without this page the link in
 * every confirmation email lands on a 404 and no account can ever be used --
 * which is exactly what happened: the mail was being sent to a route that did
 * not exist.
 *
 * The key is redeemed on mount rather than behind a button. The person already
 * expressed intent by clicking the link in their inbox, and asking them to
 * confirm the confirmation is a step that exists only to serve the
 * implementation.
 */

type State = "working" | "done" | "signIn" | "failed";

export default function VerifyEmailPage() {
  const t = useTranslations("verifyEmail");
  const router = useRouter();
  const params = useParams<{ key: string }>();
  const [state, setState] = React.useState<State>("working");
  const [message, setMessage] = React.useState("");
  const [resendTo, setResendTo] = React.useState("");
  const [resent, setResent] = React.useState(false);

  React.useEffect(() => {
    let cancelled = false;

    async function run() {
      const key = decodeURIComponent(params?.key ?? "");
      if (!key) {
        setState("failed");
        setMessage(t("missingKey"));
        return;
      }

      await primeCsrf();
      try {
        await verifyEmail(key);
        if (cancelled) return;
        setState("done");
        // Verification signs them in, so send them where they were going.
        setTimeout(() => router.replace("/onboarding"), 1200);
      } catch (caught) {
        if (cancelled) return;
        // 401 without errors: the address is confirmed, but this browser is
        // not the one that signed up, so there is nobody to sign in.
        if (caught instanceof AuthError && caught.status === 401) {
          setState("signIn");
          return;
        }
        setState("failed");
        setMessage(caught instanceof AuthError ? caught.message : t("unusable"));
      }
    }

    void run();
    return () => {
      cancelled = true;
    };
  }, [params?.key, router, t]);

  if (state === "working") {
    return (
      <div className="space-y-3 text-center" role="status">
        <Loader2 aria-hidden className="mx-auto size-6 animate-spin text-fg-subtle" />
        <h1 className="text-xl font-semibold tracking-tight text-fg">
          {t("confirming")}
        </h1>
      </div>
    );
  }

  if (state === "signIn") {
    return (
      <div className="space-y-3 text-center">
        <div className="mx-auto grid size-11 place-items-center rounded-full bg-positive/15">
          <CheckCircle2 aria-hidden className="size-5 text-positive" />
        </div>
        <h1 className="text-xl font-semibold tracking-tight text-fg">{t("confirmed")}</h1>
        <Link href="/auth/login" className="font-medium text-accent hover:underline">
          {t("signInNow")}
        </Link>
      </div>
    );
  }

  if (state === "done") {
    return (
      <div className="space-y-3 text-center">
        <div className="mx-auto grid size-11 place-items-center rounded-full bg-positive/15">
          <CheckCircle2 aria-hidden className="size-5 text-positive" />
        </div>
        <h1 className="text-xl font-semibold tracking-tight text-fg">{t("confirmed")}</h1>
        <p className="text-sm text-fg-muted">{t("taking")}</p>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="space-y-3 text-center">
        <div className="mx-auto grid size-11 place-items-center rounded-full bg-negative/10">
          <AlertTriangle aria-hidden className="size-5 text-negative" />
        </div>
        <h1 className="text-xl font-semibold tracking-tight text-fg">
          {t("failedTitle")}
        </h1>
        <p className="text-sm text-fg-muted">{message}</p>
      </div>

      {resent ? (
        <p role="status" className="text-center text-sm text-positive">
          {t("sent")}
        </p>
      ) : (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            // Deliberately optimistic: reporting whether the address exists
            // would turn this into an account oracle.
            void resendVerification(resendTo).catch(() => undefined);
            setResent(true);
          }}
        >
          <input
            type="email"
            required
            value={resendTo}
            onChange={(event) => setResendTo(event.target.value)}
            placeholder={t("emailPlaceholder")}
            aria-label={t("emailAria")}
            className="h-10 w-full rounded-[var(--radius-control)] border border-border bg-surface px-3 text-sm text-fg placeholder:text-fg-subtle"
          />
          <Button type="submit" className="w-full">
            {t("sendNew")}
          </Button>
        </form>
      )}

      <p className="text-center text-sm text-fg-muted">
        <Link href="/auth/login" className="font-medium text-accent hover:underline">
          {t("backToSignIn")}
        </Link>
      </p>
    </div>
  );
}
