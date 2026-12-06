import Link from "next/link";

export const metadata = { title: "Page not found", robots: { index: false } };

export default function NotFound() {
  return (
    <main id="main" className="mx-auto flex min-h-dvh max-w-xl flex-col justify-center px-4 py-20">
      <p className="text-sm font-medium text-accent">404</p>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight text-fg">
        That page does not exist
      </h1>
      <p className="mt-3 text-fg-muted">
        The link may be old, or the page may not have been written yet. These do exist:
      </p>
      <ul className="mt-5 space-y-2 text-sm">
        <li><Link className="text-accent hover:underline" href="/">Home</Link></li>
        <li><Link className="text-accent hover:underline" href="/pricing">Pricing</Link></li>
        <li>
          <Link className="text-accent hover:underline" href="/tools/website-audit">
            Free website sales audit
          </Link>
        </li>
        <li><Link className="text-accent hover:underline" href="/auth/login">Sign in</Link></li>
      </ul>
    </main>
  );
}
