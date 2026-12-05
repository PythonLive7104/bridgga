import Link from "next/link";

import { Card } from "@/components/ui/card";

const SECTIONS = [
  {
    href: "/settings/notifications",
    title: "Notifications",
    body: "Choose what you are told about, in the app and by email.",
  },
  {
    href: "/settings/suppression",
    title: "Opt-outs",
    body: "Who we will never write to. Add addresses or domains, and see who asked to stop.",
  },
  {
    href: "/settings/data",
    title: "Your data",
    body: "Export a copy of everything, delete the workspace, or close your login.",
  },
  {
    href: "/integrations",
    title: "Integrations",
    body: "Mailboxes, the sending domain check and the AI budget.",
  },
];

export default function SettingsPage() {
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <h1 className="text-xl font-semibold text-fg">Settings</h1>
      <div className="grid gap-3">
        {SECTIONS.map((s) => (
          <Link key={s.href} href={s.href}>
            <Card className="p-4 transition-colors hover:bg-bg-subtle">
              <h2 className="font-medium text-fg">{s.title}</h2>
              <p className="text-sm text-fg-muted">{s.body}</p>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  );
}
