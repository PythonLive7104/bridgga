"use client";

import {
  CalendarCheck,
  CalendarX,
  Check,
  CircleSlash,
  Copy,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
  UserX,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import * as React from "react";

import { CalendarConnect } from "@/components/meetings/calendar-connect";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { StatTile } from "@/components/ui/stat-tile";
import type { BookingLink, Meeting, MeetingStatusName } from "@/lib/api/types";
import {
  useBookingLinks,
  useCalendarProviders,
  useCancelMeeting,
  useMeetingReminders,
  useMeetings,
  useSetOutcome,
} from "@/lib/hooks/use-meetings";

/**
 * Meetings (PRD section 45).
 *
 * Three things this screen refuses to do.
 *
 * **It never says a meeting was held because the time passed.** A no-show
 * and a two-hour deep dive look identical to a timestamp. A finished meeting
 * sits in "Did this happen?" until a person answers, and that queue is the
 * first thing on the page because an unanswered one is the only thing here
 * that needs doing.
 *
 * **It never presents declared hours as a checked calendar.** A booking link
 * with no calendar still works and still offers times; the badge says which
 * kind of claim it is, and the meeting records which applied when it was
 * taken.
 *
 * **It does not hide a blocked reminder.** A guest who unsubscribed does not
 * get one -- the compliance guard sits behind the one send path and a
 * meeting reminder is no exception -- and the organiser is told, so they can
 * send a note from their own mailbox instead of assuming it arrived.
 */

const STATUS_TONE: Record<
  MeetingStatusName,
  "neutral" | "accent" | "positive" | "negative" | "warm" | "cold"
> = {
  scheduled: "accent",
  awaiting_outcome: "warm",
  held: "positive",
  no_show: "cold",
  cancelled: "cold",
  rescheduled: "neutral",
};

function when(value: string, locale: string, zone?: string): string {
  return new Date(value).toLocaleString(locale, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    ...(zone ? { timeZone: zone } : {}),
  });
}

function Reminders({ id }: { id: string }) {
  const t = useTranslations("meetings");
  const reminders = useMeetingReminders(id);
  const rows = reminders.data ?? [];
  if (!rows.length) return null;

  const blocked = rows.filter((row) => row.status === "blocked");
  return (
    <div className="mt-2 space-y-1 text-xs">
      {blocked.length > 0 ? (
        <p className="flex items-start gap-1.5 text-fg">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-negative" aria-hidden />
          <span>
            {t("notSent", { count: blocked.length, detail: blocked[0]?.detail ?? "" })}
          </span>
        </p>
      ) : null}
      <p className="text-fg-subtle">
        {t("reminders")}{" "}
        {rows
          .map((row) =>
            t("beforeStatus", {
              when:
                row.minutes_before >= 1440
                  ? t("aDay")
                  : t("minutes", { count: row.minutes_before }),
              status: t.has(`reminderStatus.${row.status}`)
                ? t(`reminderStatus.${row.status}`)
                : row.status,
            }),
          )
          .join(", ")}
      </p>
    </div>
  );
}

function MeetingRow({ meeting }: { meeting: Meeting }) {
  const t = useTranslations("meetings");
  const locale = useLocale();
  const outcome = useSetOutcome();
  const cancel = useCancelMeeting();
  const [open, setOpen] = React.useState(false);

  return (
    <li className="border-b border-border p-4 last:border-0">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-fg">
            {meeting.guest_name || meeting.guest_email}
            {meeting.company_name ? (
              <span className="font-normal text-fg-subtle">
                {" "}
                · {meeting.company_name}
              </span>
            ) : null}
          </p>
          <p className="mt-0.5 text-xs text-fg-subtle">
            {when(meeting.starts_at, locale, meeting.timezone_name)} (
            {meeting.timezone_name}) · {meeting.duration_minutes} min
            {meeting.booking_link_title ? ` · ${meeting.booking_link_title}` : ""}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {/* Recorded at booking time, because it cannot be worked out
              later. It is what lets a double-booking be explained. */}
          {meeting.calendar_was_checked ? (
            <Badge tone="neutral" title={t("calendarCheckedTitle")}>
              <ShieldCheck className="size-3" aria-hidden />
              {t("calendarChecked")}
            </Badge>
          ) : (
            <Badge tone="neutral" title={t("notCheckedTitle")}>
              <ShieldAlert className="size-3" aria-hidden />
              {t("notChecked")}
            </Badge>
          )}
          <Badge tone={STATUS_TONE[meeting.status]}>
            {t(`status.${meeting.status}`)}
          </Badge>
        </div>
      </div>

      {meeting.opportunity_title ? (
        <p className="mt-1.5 text-xs text-fg-muted">
          {t("deal", { title: meeting.opportunity_title })}
          {/* Associated, never advanced. Booking a meeting does not move a
              stage - that is the salesperson's call. */}
          <span className="text-fg-subtle">{t("stageYours")}</span>
        </p>
      ) : null}

      {meeting.status === "awaiting_outcome" ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="text-xs text-fg-subtle">{t("timePassed")}</span>
          <Button
            variant="secondary"
            size="sm"
            loading={outcome.isPending}
            onClick={() => outcome.mutate({ id: meeting.id, status: "held" })}
          >
            <Check className="size-3.5" aria-hidden />
            {t("happened")}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            loading={outcome.isPending}
            onClick={() => outcome.mutate({ id: meeting.id, status: "no_show" })}
          >
            <UserX className="size-3.5" aria-hidden />
            {t("noShow")}
          </Button>
        </div>
      ) : null}

      {meeting.status === "scheduled" ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button
            variant="ghost"
            size="sm"
            loading={cancel.isPending}
            onClick={() => {
              const reason = window.prompt(t("whyOff")) ?? "";
              cancel.mutate({ id: meeting.id, reason });
            }}
          >
            <CircleSlash className="size-3.5" aria-hidden />
            {t("cancel")}
          </Button>
          <button
            type="button"
            className="text-xs text-fg-subtle underline"
            onClick={() => setOpen((value) => !value)}
          >
            {open ? t("hideReminders") : t("remindersBtn")}
          </button>
        </div>
      ) : null}

      {meeting.cancel_reason ? (
        <p className="mt-2 text-xs text-fg-muted">
          {t("reason", { reason: meeting.cancel_reason })}
        </p>
      ) : null}
      {open ? <Reminders id={meeting.id} /> : null}
    </li>
  );
}

function LinkCard({ link }: { link: BookingLink }) {
  const t = useTranslations("meetings");
  const [copied, setCopied] = React.useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(`${window.location.origin}${link.public_path}`);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  return (
    <li className="rounded-lg border border-border bg-surface p-3">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-fg">{link.title}</p>
          <p className="mt-0.5 text-xs text-fg-subtle">
            {link.duration_minutes} min · {link.timezone_name} ·{" "}
            {link.available_from.slice(0, 5)}–{link.available_to.slice(0, 5)}
          </p>
        </div>
        <Button variant="ghost" size="sm" onClick={() => void copy()}>
          {copied ? (
            <Check className="size-3.5" aria-hidden />
          ) : (
            <Copy className="size-3.5" aria-hidden />
          )}
          {copied ? t("copied") : t("copyLink")}
        </Button>
      </div>

      {/* The sentence that matters. Offering declared hours is useful; it
          is not the same claim as a checked calendar, and the difference
          has to be visible. */}
      <p className="mt-2 flex items-start gap-1.5 text-xs">
        {link.checks_a_calendar ? (
          <>
            <ShieldCheck className="mt-0.5 size-3.5 shrink-0 text-positive" aria-hidden />
            <span className="text-fg-muted">
              {t("checkedAgainst", { provider: link.calendar_provider ?? "" })}
            </span>
          </>
        ) : (
          <>
            <ShieldAlert
              className="mt-0.5 size-3.5 shrink-0 text-fg-subtle"
              aria-hidden
            />
            <span className="text-fg-subtle">{t("statedOnly")}</span>
          </>
        )}
      </p>
    </li>
  );
}

export default function MeetingsPage() {
  const t = useTranslations("meetings");
  const [mine, setMine] = React.useState(false);
  const { meetings, total, isLoading } = useMeetings({ mine });
  const { links } = useBookingLinks();
  const providers = useCalendarProviders();

  const needsOutcome = meetings.filter((row) => row.status === "awaiting_outcome");
  const upcoming = meetings.filter((row) => row.status === "scheduled");
  const decided = meetings.filter(
    (row) => row.status !== "awaiting_outcome" && row.status !== "scheduled",
  );
  const held = decided.filter((row) => row.status === "held").length;
  const known = decided.filter((row) => row.outcome_is_known).length;

  const blockedProviders = (providers.data?.providers ?? []).filter(
    (item) => !item.available,
  );

  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-8">
      <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-fg">{t("title")}</h1>
          <p className="mt-1 text-sm text-fg-subtle">{t("intro")}</p>
        </div>
        <Button
          variant={mine ? "secondary" : "ghost"}
          size="sm"
          onClick={() => setMine((value) => !value)}
        >
          {mine ? t("showingMine") : t("showMine")}
        </Button>
      </header>

      <div className="mb-5 grid gap-3 sm:grid-cols-3">
        <StatTile
          label={t("needAnswer")}
          value={String(needsOutcome.length)}
          hint={t("needAnswerHint")}
        />
        <StatTile
          label={t("comingUp")}
          value={String(upcoming.length)}
          hint={t("comingUpHint")}
        />
        <StatTile
          label={t("showRate")}
          value={known > 0 ? `${Math.round((held / known) * 100)}%` : t("notMeasured")}
          hint={known > 0 ? t("showRateHint", { held, known }) : t("showRateNone")}
        />
      </div>

      {needsOutcome.length > 0 ? (
        <Card className="mb-5 border-signal-warm/40">
          <CardHeader>
            <CardTitle>{t("didThese")}</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            <ul>
              {needsOutcome.map((meeting) => (
                <MeetingRow key={meeting.id} meeting={meeting} />
              ))}
            </ul>
          </CardContent>
        </Card>
      ) : null}

      <div className="grid gap-5 lg:grid-cols-[1fr_20rem]">
        <Card>
          <CardHeader>
            <CardTitle>{t("everythingElse")}</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {isLoading ? (
              <div className="m-4 h-40 animate-pulse rounded-lg bg-bg-subtle" aria-busy />
            ) : total === 0 ? (
              <div className="p-4">
                <EmptyState title={t("emptyTitle")} description={t("emptyBody")} />
              </div>
            ) : (
              <ul>
                {[...upcoming, ...decided].map((meeting) => (
                  <MeetingRow key={meeting.id} meeting={meeting} />
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <div className="space-y-5">
          <Card>
            <CardHeader>
              <CardTitle>{t("bookingLinks")}</CardTitle>
            </CardHeader>
            <CardContent className="pt-0">
              {links.length === 0 ? (
                <p className="text-sm text-fg-subtle">{t("noLinks")}</p>
              ) : (
                <ul className="space-y-2">
                  {links.map((link) => (
                    <LinkCard key={link.id} link={link} />
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <CalendarConnect />

          {blockedProviders.length > 0 ? (
            <Card>
              <CardHeader>
                <CardTitle>{t("notConnectable")}</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3 pt-0">
                {/* Named rather than hidden or shown as a button that
                    fails. Somebody clicking a broken connect flow
                    concludes the product is broken, not unfinished. */}
                {blockedProviders.map((item) => (
                  <div key={item.provider}>
                    <p className="flex items-center gap-1.5 text-sm text-fg">
                      <CalendarX className="size-3.5 text-fg-subtle" aria-hidden />
                      {item.label}
                    </p>
                    <p className="mt-0.5 text-xs text-fg-subtle">{item.blocked_by}</p>
                  </div>
                ))}
              </CardContent>
            </Card>
          ) : null}

          <Card>
            <CardContent className="flex items-start gap-2 p-4 text-xs text-fg-subtle">
              <CalendarCheck className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              <span>{t("note")}</span>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
