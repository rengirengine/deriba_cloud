import type { Metadata } from "next";
import { SeatPrices } from "@/app/(site)/SeatPrices";
import styles from "@/wiki/wiki.module.css";

export const metadata: Metadata = { title: "Prices" };

export default function PricesInDashboardPage() {
  return (
    <div className={styles.article}>
      <h1>Prices</h1>
      <SeatPrices base="/app/" />
      <p>
        Owners can <a href="/app/settings/#seats">view the seats of the company</a> in the settings. If you have a different role, you can
        find the owners of your company on the page <a href="/app/team/">Team</a>.
      </p>
    </div>
  );
}
