import type { ReactNode } from "react";
import styles from "../(site)/site.module.css";

/** The pages that the App Store app opens. They must not link to prices or the shop, because Apple rejects apps
 * that show another way to buy them (guideline 3.1.1). */
export default function MacLayout({ children }: { children: ReactNode }) {
  return (
    <div className={styles.site}>
      <header className={styles.header}>
        <span className={styles.name}>
          {/* eslint-disable-next-line @next/next/no-img-element -- Images are not optimized in a static export. */}
          <img src="/logo.png" alt="" width={28} height={28} />
          Deriba
        </span>
      </header>
      <main>{children}</main>
      <footer className={styles.footer}>
        <a href="/app-store/support/">Support</a>
        <a href="/app-store/privacy/">Privacy</a>
      </footer>
    </div>
  );
}
