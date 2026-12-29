import type { Metadata } from "next";
import { Support } from "@/app/(site)/Support";
import styles from "@/wiki/wiki.module.css";

export const metadata: Metadata = { title: "Support" };

export default function SupportInDashboardPage() {
  return (
    <div className={styles.article}>
      <Support base="/app/" />
    </div>
  );
}
