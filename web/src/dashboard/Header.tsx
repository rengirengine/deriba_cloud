"use client";

import { usePathname } from "next/navigation";
import { SignOut } from "./SignOut";

const PAGES = [
  { address: "/app/", label: "Overview" },
  { address: "/app/macs/", label: "Macs" },
  { address: "/app/team/", label: "Team" },
  { address: "/app/settings/", label: "Settings" },
];
/** Pages without their own link in the navigation. */
const PARENTS: Record<string, string> = { "/app/mac/": "/app/macs/" };

/** The links load complete pages. The browser then resets the focus and announces the title, and the server checks the sign-in. */
export function Header() {
  // Null outside of Next.js, for example in tests.
  const path = (usePathname() as string | null) ?? "";
  const present = PARENTS[path] ?? path;
  return (
    <header className="header">
      <div className="bar">
        <p>
          <strong>Deriba</strong> <span className="secondary">Alpha</span>
        </p>
        <div className="account">
          <a href="/app/help/" aria-current={path.startsWith("/app/help/") ? "page" : undefined}>
            Help
          </a>
          <SignOut />
        </div>
      </div>
      <nav className="bar" aria-label="Main">
        {PAGES.map(({ address, label }) => (
          <a key={address} href={address} aria-current={present === address ? (path === address ? "page" : "true") : undefined}>
            {label}
          </a>
        ))}
      </nav>
    </header>
  );
}
