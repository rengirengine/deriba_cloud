import type { Metadata } from "next";
import { PERSONAL_PRICE, TRIAL_DAYS } from "@/prices";
import styles from "../site.module.css";

export const metadata: Metadata = {
  title: "Prices",
  description: `The full version of Deriba for your own Mac costs ${PERSONAL_PRICE} once. You can test all features for ${TRIAL_DAYS} days before you buy it.`,
};

/** The features, and whether they remain available after the trial without the full version. */
const FEATURES = [
  ["Continuous measurements of your connection", true],
  ["Notifications about connection problems", true],
  ["Repairs that you start yourself", true],
  ["Measurements of the last 24 hours", true],
  ["Older measurements", false],
  ["Automatic repairs", false],
  ["Answers to questions in your own words", false],
  ["Automatic explanations of problems by Claude or ChatGPT", false],
  ["Reports for your internet provider", false],
] as const;

export default function PricingPage() {
  return (
    <>
      <h1>Prices</h1>
      <p className={styles.price}>{PERSONAL_PRICE} once</p>
      <p>
        You can use all features of Deriba on your own Mac for {TRIAL_DAYS} days without an account or a payment. Afterwards, you can buy
        the full version, which does not require a subscription, or continue to use the free features. The app requires macOS 26 or later
        and Apple silicon.
      </p>
      <p className={styles.buttons}>
        <a className="button main" href="/buy/">
          Buy Deriba
        </a>
        <a className="button" href="/downloads/Deriba.dmg">
          Download for Mac
        </a>
      </p>

      <h2>Features after the trial</h2>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">Feature</th>
            <th scope="col">Free</th>
            <th scope="col">Full version</th>
          </tr>
        </thead>
        <tbody>
          {FEATURES.map(([name, isFree]) => (
            <tr key={name}>
              <th scope="row">{name}</th>
              <td>{isFree ? "Yes" : "No"}</td>
              <td>Yes</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        Because Deriba continues to store the older measurements, you can view them again if you buy the full version later. Claude and
        ChatGPT require your own API key, for which Anthropic or OpenAI charges you directly.
      </p>

      <h2>Payment</h2>
      <p>
        Our reseller Paddle processes the payment and displays the tax of your country before you pay. If you want your money back, read{" "}
        <a href="/refunds/">how to request a refund</a>.
      </p>

      <h2>Companies</h2>
      <p>
        Companies pay per Mac and month. <a href="/companies/pricing/">See the prices for companies</a>
      </p>
    </>
  );
}
