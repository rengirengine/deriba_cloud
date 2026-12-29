import type { Metadata } from "next";
import { euros, SEAT_PRICE } from "@/prices";
import styles from "../home.module.css";
import { Rows } from "../Rows";

export const metadata: Metadata = {
  title: "Deriba for companies",
  description: "Deriba repairs the internet connections of your employees’ Macs and shows the problems of all offices in one dashboard.",
};

const IN_THE_DASHBOARD = [
  [
    "Problems of all offices",
    "On the Overview page, your IT team can see which Macs and offices have a connection problem at the moment, and what probably causes it.",
  ],
  [
    "Repairs for several Macs",
    "If several Macs in an office require the same repair, you can start it for all of them at once. The repairs begin within about a minute on all Macs that are online.",
  ],
  [
    "Earlier problems",
    "If an employee reports a problem of the previous day, Deriba determines from its measurements whether the Wi-Fi of this Mac, the office network or the internet provider caused it.",
  ],
  [
    "Rules for repairs",
    "You can allow Deriba to restart Wi-Fi, request a new IP address and clear the DNS cache automatically, or require it to ask for permission first. An instruction such as “Never disconnect the VPN in Berlin” applies to one office only.",
  ],
  [
    "Notifications",
    "Deriba informs your team by e-mail, in Slack, in Microsoft Teams or in your ticket system when an office has been offline for 3 minutes. Deriba recognizes such an outage if at least three Macs in the office lose their connection at the same time.",
  ],
];

export default function CompaniesPage() {
  return (
    <div className={styles.home}>
      <section className={styles.start}>
        <h1>Deriba repairs the internet connections of your employees’ Macs</h1>
        <p className={styles.lead}>
          Deriba finds the cause of connection problems on the Macs of your company and repairs them without a visit from your IT team. The
          dashboard shows the state of all Macs, in your offices and at the homes of your employees.
        </p>
        <div className={styles.buttons}>
          <a className="button main" href="/app/">
            Create an account for your company
          </a>
          <a className="button" href="/companies/pricing/">
            See the prices
          </a>
        </div>
        <p className="secondary">
          Deriba for companies is currently a free alpha version. After this phase, companies will pay {euros(SEAT_PRICE)} per month
          for each Mac.
        </p>
      </section>

      <section>
        <h2>The dashboard for your IT team</h2>
        <Rows rows={IN_THE_DASHBOARD} />
      </section>

      <section className={styles.text}>
        <h2>Installation</h2>
        <p>
          You can install Deriba with Jamf, Intune, Iru, Mosyle or Fleet, and your employees do not have to do anything. If you do not use
          device management, send an installation link to your employees. The package requires macOS 13 or later and Apple silicon.
        </p>
        <p>
          <a href="/help/company/">Read how to set up Deriba for a company</a>
        </p>
      </section>

      <section className={styles.text}>
        <h2>Privacy of your employees</h2>
        <p>
          The dashboard never shows the websites that your employees visit or the names of their Wi-Fi networks. While a Mac is at the home
          of an employee, your company can see a current problem only if Deriba offers a repair for it. For earlier problems and repairs,
          the dashboard contains only the days on which they occurred, except for the repairs that your IT team started.
        </p>
        <p>
          <a href="/privacy/">Read which data Deriba stores and sends</a>
        </p>
      </section>
    </div>
  );
}
