"use client";

import { Plus, Trash2 } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type { CompanyProfile } from "@/lib/api/types";
import { useCompanyProfile } from "@/lib/hooks/use-company-profile";
import { cn } from "@/lib/utils";

type Kind = CompanyProfile["seller_kind"];

const KINDS: { id: Kind; name: string; hint: string }[] = [
  { id: "business", name: "A business", hint: "A company or team" },
  { id: "freelancer", name: "A freelancer", hint: "One person selling their own work" },
];

/** Choose who is selling. Saves straight away. */
export function SellerKindToggle({ disabled }: { disabled?: boolean }) {
  const { profile, save } = useCompanyProfile();
  if (!profile) return null;

  return (
    <div
      role="radiogroup"
      aria-label="I am selling as"
      className="grid gap-2 sm:grid-cols-2"
    >
      {KINDS.map((kind) => (
        <button
          key={kind.id}
          type="button"
          role="radio"
          aria-checked={profile.seller_kind === kind.id}
          disabled={disabled || save.isPending}
          onClick={() => {
            if (profile.seller_kind !== kind.id) save.mutate({ seller_kind: kind.id });
          }}
          className={cn(
            "rounded-lg border p-3 text-left transition-colors",
            profile.seller_kind === kind.id
              ? "border-accent bg-accent-subtle"
              : "border-border bg-bg hover:bg-bg-subtle",
          )}
        >
          <span className="block text-sm font-medium text-fg">{kind.name}</span>
          <span className="text-xs text-fg-muted">{kind.hint}</span>
        </button>
      ))}
    </div>
  );
}

/**
 * What a freelancer tells the product about themselves.
 *
 * All of it is written here by the person and nothing is filled in for them.
 * Past results matter most: they are the only proof an email may cite, and
 * they are cited exactly as written. A freelancer who adds none gets messages
 * that claim none.
 */
export function SellerDetails({ canManage }: { canManage: boolean }) {
  const { profile, save } = useCompanyProfile();

  const [services, setServices] = React.useState("");
  const [rate, setRate] = React.useState("");
  const [availability, setAvailability] = React.useState("");
  const [proof, setProof] = React.useState<{ result: string; link: string }[]>([]);
  const [error, setError] = React.useState("");

  React.useEffect(() => {
    if (!profile) return;
    setServices(profile.freelancer_services.join("\n"));
    setRate(profile.freelancer_rate_note);
    setAvailability(profile.freelancer_availability);
    setProof(profile.freelancer_proof);
  }, [profile]);

  if (!profile) return null;
  const freelancer = profile.seller_kind === "freelancer";

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    setError("");
    save.mutate(
      {
        freelancer_services: services
          .split("\n")
          .map((line) => line.trim())
          .filter(Boolean),
        freelancer_rate_note: rate.trim(),
        freelancer_availability: availability.trim(),
        freelancer_proof: proof.filter((entry) => entry.result.trim()),
      },
      {
        onError: (e) => setError(e instanceof Error ? e.message : "Could not save."),
      },
    );
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Who is selling</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <SellerKindToggle disabled={!canManage} />

        {freelancer ? (
          <form onSubmit={submit} className="space-y-4">
            <p className="text-sm text-fg-muted">
              We use this to pick clients who hire freelancers and to write in the first
              person. Only what you write here is ever quoted.
            </p>

            <label className="block space-y-1.5">
              <span className="text-sm font-medium text-fg">Services you offer</span>
              <textarea
                value={services}
                onChange={(e) => setServices(e.target.value)}
                disabled={!canManage}
                rows={4}
                placeholder={
                  "Django development\nAPI integrations\nWebsite performance fixes"
                }
                className="w-full rounded-[var(--radius-control)] border border-border bg-bg p-2 text-sm text-fg"
              />
              <span className="text-xs text-fg-muted">One per line, up to 10.</span>
            </label>

            <div className="grid gap-3 sm:grid-cols-2">
              <Input
                label="Your rates"
                value={rate}
                onChange={(e) => setRate(e.target.value)}
                disabled={!canManage}
                placeholder="From $40 an hour, or fixed-price projects"
                hint="Optional. Quoted as you write it."
              />
              <Input
                label="Availability"
                value={availability}
                onChange={(e) => setAvailability(e.target.value)}
                disabled={!canManage}
                placeholder="Taking new clients from January"
              />
            </div>

            <fieldset className="space-y-2">
              <legend className="text-sm font-medium text-fg">
                Results you can point to
              </legend>
              <p className="text-xs text-fg-muted">
                Real results only, with a link if there is one. Emails will cite these
                exactly as written and nothing else. Add none, and emails claim none.
              </p>
              {proof.map((entry, index) => (
                <div key={index} className="flex flex-wrap items-start gap-2">
                  <input
                    aria-label={`Result ${index + 1}`}
                    value={entry.result}
                    onChange={(e) =>
                      setProof(
                        proof.map((p, i) =>
                          i === index ? { ...p, result: e.target.value } : p,
                        ),
                      )
                    }
                    disabled={!canManage}
                    placeholder="Cut an invoice parser's runtime from 40s to 6s"
                    className="h-9 min-w-64 flex-1 rounded-[var(--radius-control)] border border-border bg-bg px-2 text-sm text-fg"
                  />
                  <input
                    aria-label={`Link for result ${index + 1}`}
                    value={entry.link}
                    onChange={(e) =>
                      setProof(
                        proof.map((p, i) =>
                          i === index ? { ...p, link: e.target.value } : p,
                        ),
                      )
                    }
                    disabled={!canManage}
                    placeholder="https:// link (optional)"
                    className="h-9 w-56 rounded-[var(--radius-control)] border border-border bg-bg px-2 text-sm text-fg"
                  />
                  {canManage ? (
                    <button
                      type="button"
                      aria-label={`Remove result ${index + 1}`}
                      onClick={() => setProof(proof.filter((_, i) => i !== index))}
                      className="grid size-9 place-items-center rounded text-fg-muted hover:bg-bg-subtle hover:text-negative"
                    >
                      <Trash2 className="size-4" />
                    </button>
                  ) : null}
                </div>
              ))}
              {canManage && proof.length < 8 ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setProof([...proof, { result: "", link: "" }])}
                >
                  <Plus aria-hidden className="size-4" /> Add a result
                </Button>
              ) : null}
            </fieldset>

            {error ? (
              <p role="alert" className="text-sm text-negative">
                {error}
              </p>
            ) : null}
            {canManage ? (
              <Button type="submit" loading={save.isPending}>
                Save
              </Button>
            ) : null}
          </form>
        ) : null}
      </CardContent>
    </Card>
  );
}
