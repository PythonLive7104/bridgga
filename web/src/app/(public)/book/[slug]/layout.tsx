import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

/** The page is a client component, so its tab title is set here. */
export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("booking");
  return { title: t("metaTitle") };
}

export default function BookingLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return children;
}
