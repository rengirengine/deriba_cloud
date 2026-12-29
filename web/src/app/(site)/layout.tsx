import type { ReactNode } from "react";
import { SiteNavigation } from "./SiteNavigation";
import styles from "./site.module.css";

const PAGES = [
  ["/help/", "Help"],
  ["/pricing/", "Prices"],
  ["/companies/", "For companies"],
  ["/support/", "Support"],
  ["/privacy/", "Privacy"],
  ["/refunds/", "Refunds"],
  ["/about/", "About Deriba"],
];

/** The website, whose pages everybody can read. The dashboard has its own layout and its own copies of the pages that both need.
 * Plain links instead of <Link>, which also requests files that Django does not serve. */
export default function SiteLayout({ children }: { children: ReactNode }) {
  return (
    <div className={styles.site}>
      <a className="skip" href="#content">
        Skip to content
      </a>
      <header className={styles.header}>
        <a className={styles.name} href="/">
          {/* eslint-disable-next-line @next/next/no-img-element -- Images are not optimized in a static export. */}
          <img src="/logo.png" alt="" width={28} height={28} />
          Deriba
        </a>
        <SiteNavigation />
      </header>
      <main id="content" tabIndex={-1}>
        {children}
      </main>
      <footer>
        <nav className={styles.footer} aria-label="All pages">
          {PAGES.map(([address, name]) => (
            <a key={address} href={address}>
              {name}
            </a>
          ))}
        </nav>
      </footer>
    </div>
  );
}
