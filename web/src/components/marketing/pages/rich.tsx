import Link from "next/link";

/** For `t.rich`: turns `<link>text</link>` in a message into a link to `href`. */
export function linkTo(href: string, internal = true) {
  const Anchor = (chunks: React.ReactNode) =>
    internal ? (
      <Link className="text-accent hover:underline" href={href}>
        {chunks}
      </Link>
    ) : (
      <a className="text-accent hover:underline" href={href}>
        {chunks}
      </a>
    );
  return Anchor;
}
