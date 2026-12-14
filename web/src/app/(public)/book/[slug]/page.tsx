"use client";

import { CalendarCheck, Check, Clock, MapPin, ShieldAlert } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { use } from "react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type { Slot } from "@/lib/api/types";
import { useBookSlot, usePublicBooking } from "@/lib/hooks/use-meetings";
import { cn } from "@/lib/utils";

/**
 * The booking page a stranger opens (PRD section 45).
 *
 * Outside the app shell and outside any session: the whole point is a link
 * somebody who has never heard of this product can follow.
 *
 * **The claim about availability is printed, not implied.** When a calendar
 * was checked it says so; when it was not, it says these are stated hours
 * and a time may already be taken. Showing a tidy grid of times either way
 * would be presenting the weaker claim as the stronger one, and the person
 * who finds out is the guest, by being double-booked.
 *
 * It does not say *why* a calendar was not checked. "Their calendar sync is
 * broken" is the organiser's business, and the API does not send it here.
 *
 * **A clash is a sentence, not a status code.** Somebody can be looking at
 * the same slot, so a refusal has to read as an instruction: pick another.
 */

function groupByDay(slots: Slot[]): Map<string, Slot[]> {
  const byDay = new Map<string, Slot[]>();
  for (const slot of slots) {
    const existing = byDay.get(slot.local_date) ?? [];
    existing.push(slot);
    byDay.set(slot.local_date, existing);
  }
  return byDay;
}

function dayLabel(value: string, locale: string): string {
  return new Date(`${value}T12:00:00`).toLocaleDateString(locale, {
    weekday: "long",
    day: "numeric",
    month: "long",
  });
}

export default function BookingPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  const t = useTranslations("booking");
  const locale = useLocale();
  const page = usePublicBooking(slug);
  const book = useBookSlot(slug);

  const [picked, setPicked] = React.useState<Slot>();
  const [name, setName] = React.useState("");
  const [email, setEmail] = React.useState("");
  const [note, setNote] = React.useState("");

  const guestZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

  if (page.isLoading) {
    return (
      <main className="mx-auto w-full max-w-2xl px-4 py-16">
        <div className="h-72 animate-pulse rounded-xl bg-bg-subtle" aria-busy />
      </main>
    );
  }

  if (page.isError || !page.data) {
    return (
      <main className="mx-auto w-full max-w-2xl px-4 py-16">
        <h1 className="text-xl font-semibold text-fg">{t("unavailable")}</h1>
        <p className="mt-2 text-sm text-fg-subtle">{t("unavailableBody")}</p>
      </main>
    );
  }

  const data = page.data;

  if (book.isSuccess) {
    return (
      <main className="mx-auto w-full max-w-2xl px-4 py-16">
        <Card>
          <CardContent className="p-8 text-center">
            <Check className="mx-auto size-8 text-positive" aria-hidden />
            <h1 className="mt-3 text-xl font-semibold text-fg">{t("booked")}</h1>
            <p className="mt-2 text-sm text-fg">
              {new Date(book.data.starts_at).toLocaleString(locale, {
                weekday: "long",
                day: "numeric",
                month: "long",
                hour: "2-digit",
                minute: "2-digit",
              })}{" "}
              <span className="text-fg-subtle">({guestZone})</span>
            </p>
            {book.data.location ? (
              <p className="mt-1 text-sm text-fg-subtle">{book.data.location}</p>
            ) : null}
            <p className="mt-4 text-xs text-fg-subtle">{t("reminder")}</p>
          </CardContent>
        </Card>
      </main>
    );
  }

  const byDay = groupByDay(data.slots);

  return (
    <main className="mx-auto w-full max-w-3xl px-4 py-12">
      <header className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight text-fg">{data.title}</h1>
        {data.description ? (
          <p className="mt-2 text-sm text-fg-muted">{data.description}</p>
        ) : null}
        <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm text-fg-subtle">
          <span className="flex items-center gap-1.5">
            <Clock className="size-4" aria-hidden />
            {t("minutes", { count: data.duration_minutes })}
          </span>
          {data.location ? (
            <span className="flex items-center gap-1.5">
              <MapPin className="size-4" aria-hidden />
              {data.location}
            </span>
          ) : null}
        </div>
      </header>

      {/* Printed, not implied. The guest is the one who pays for a slot
          that was never checked, so they are told which kind it is. */}
      <p
        className={cn(
          "mb-5 flex items-start gap-2 rounded-lg border p-3 text-sm",
          data.verified
            ? "border-positive/30 bg-positive/8 text-fg"
            : "border-border bg-bg-subtle text-fg-muted",
        )}
      >
        {data.verified ? (
          <CalendarCheck className="mt-0.5 size-4 shrink-0 text-positive" aria-hidden />
        ) : (
          <ShieldAlert className="mt-0.5 size-4 shrink-0 text-fg-subtle" aria-hidden />
        )}
        {data.claim}
      </p>

      {data.slots.length === 0 ? (
        <p className="text-sm text-fg-subtle">{t("noTimes")}</p>
      ) : (
        <div className="grid gap-6 md:grid-cols-[1fr_18rem]">
          <div className="space-y-5">
            {[...byDay.entries()].slice(0, 7).map(([day, slots]) => (
              <section key={day}>
                <h2 className="mb-2 text-sm font-medium text-fg">
                  {dayLabel(day, locale)}
                </h2>
                <div className="flex flex-wrap gap-2">
                  {slots.map((slot) => (
                    <button
                      key={slot.starts_at}
                      type="button"
                      onClick={() => setPicked(slot)}
                      className={cn(
                        "tabular rounded-lg border px-3 py-1.5 text-sm transition",
                        picked?.starts_at === slot.starts_at
                          ? "border-accent bg-accent-subtle text-accent"
                          : "border-border text-fg-muted hover:border-border-strong",
                      )}
                    >
                      {slot.local_time}
                    </button>
                  ))}
                </div>
              </section>
            ))}
            <p className="text-xs text-fg-subtle">
              {t("timesIn", { zone: data.timezone })}
            </p>
          </div>

          <Card className="h-fit">
            <CardContent className="space-y-3 p-4">
              <p className="text-sm font-medium text-fg">
                {picked
                  ? t("atTime", {
                      day: dayLabel(picked.local_date, locale),
                      time: picked.local_time,
                    })
                  : t("pick")}
              </p>

              <Input
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder={t("name")}
                aria-label={t("name")}
              />
              <Input
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder={t("email")}
                type="email"
                required
                aria-label={t("email")}
              />
              <textarea
                value={note}
                onChange={(event) => setNote(event.target.value)}
                placeholder={t("note")}
                aria-label={t("note")}
                rows={3}
                className="w-full rounded-[var(--radius-control)] border border-border bg-surface px-3 py-2 text-sm text-fg placeholder:text-fg-subtle"
              />

              <Button
                className="w-full"
                disabled={!picked || !email.includes("@")}
                loading={book.isPending}
                onClick={() =>
                  picked &&
                  book.mutate({
                    starts_at: picked.starts_at,
                    email,
                    name,
                    note,
                    timezone: guestZone,
                  })
                }
              >
                {t("book")}
              </Button>

              {/* A clash reads as an instruction, because somebody else can
                  be looking at the same slot right now. */}
              {book.isError ? (
                <p className="text-sm text-negative">{t("failed")}</p>
              ) : null}
            </CardContent>
          </Card>
        </div>
      )}
    </main>
  );
}
