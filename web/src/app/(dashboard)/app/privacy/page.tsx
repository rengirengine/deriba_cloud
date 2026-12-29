import type { Metadata } from "next";
import { Privacy } from "@/app/(site)/Privacy";
import styles from "@/wiki/wiki.module.css";

export const metadata: Metadata = { title: "Privacy" };

export default function PrivacyInDashboardPage() {
  return (
    <div className={styles.article}>
      <Privacy base="/app/" />
    </div>
  );
}
