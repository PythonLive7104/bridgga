import { getTranslations } from "next-intl/server";
import Link from "next/link";

import { Card } from "@/components/ui/card";

const SECTIONS = [
  { href: "/settings/notifications", key: "notifications" },
  { href: "/settings/suppression", key: "optouts" },
  { href: "/settings/data", key: "data" },
  { href: "/integrations", key: "integrations" },
] as const;

export default async function SettingsPage() {
  const t = await getTranslations("settings");
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <h1 className="text-xl font-semibold text-fg">{t("title")}</h1>
      <div className="grid gap-3">
        {SECTIONS.map((s) => (
          <Link key={s.href} href={s.href}>
            <Card className="p-4 transition-colors hover:bg-bg-subtle">
              <h2 className="font-medium text-fg">{t(`${s.key}.title`)}</h2>
              <p className="text-sm text-fg-muted">{t(`${s.key}.body`)}</p>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  );
}
