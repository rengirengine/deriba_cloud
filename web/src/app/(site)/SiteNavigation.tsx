"use client";

import { usePathname } from "next/navigation";

/** The last link leads to the sign-in page unless the visitor is already signed in. The static pages cannot know
 * this, so the link names the place instead of the sign-in. */
const PAGES = [
  ["/companies/", "For companies"],
  ["/pricing/", "Prices"],
  ["/help/", "Help"],
  ["/app/", "Dashboard"],
] as const;

export function SiteNavigation() {
  // Null outside of Next.js, for example in tests.
  const path = (usePathname() as string | null) ?? "";
  // Owners arrive on this page from the dashboard to pay for seats.
  if (path.startsWith("/buy")) return null;
  return (
    <nav aria-label="Main">
      {PAGES.map(([address, name]) => (
        <a key={address} href={address} aria-current={path === address ? "page" : path.startsWith(address) ? "true" : undefined}>
          {name}
        </a>
      ))}
    </nav>
  );
}
