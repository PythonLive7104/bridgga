import type { Metadata } from "next";

/**
 * Gives a page its social-sharing tags and image alongside its own title.
 *
 * A page that sets `openGraph` replaces the layout's whole object, and with it
 * the share image, so a page that wrote its own title would silently lose the
 * picture. Going through this means every public page carries the same set:
 * title, description, address, and the generated image.
 */
export function withSocial(
  meta: Metadata & {
    title: string;
    description: string;
    alternates: { canonical: string };
  },
): Metadata {
  const image = "/opengraph-image";
  const url = meta.alternates.canonical;
  return {
    ...meta,
    openGraph: {
      title: meta.title,
      description: meta.description,
      url,
      type: "website",
      images: [image],
      ...meta.openGraph,
    },
    twitter: {
      card: "summary_large_image",
      title: meta.title,
      description: meta.description,
      images: [image],
    },
  };
}
