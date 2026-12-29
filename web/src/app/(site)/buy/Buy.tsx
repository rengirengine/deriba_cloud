"use client";

import { type ReactNode, useEffect, useEffectEvent, useState } from "react";
import { useAddress } from "@/dashboard/useAddress";
import { useClick } from "@/dashboard/useClick";
import { openPayment, type Shop } from "@/paddle";
import { PERSONAL_PRICE } from "@/prices";
import styles from "../site.module.css";

/** The answer of GET /api/shop. Nobody can buy anything if it does not contain the settings of Paddle. */
interface Found {
  paddle: Shop | null;
}

async function readShop(): Promise<Found> {
  const response = await fetch("/api/shop").catch(() => undefined);
  if (!response?.ok) throw new Error("The server is not responding. Try again in a minute.");
  return response.json() as Promise<Found>;
}

/** The checkout for personal licenses and seats of companies, because Paddle allows only one payment page. Owners arrive here
 * from the settings, and the address then contains the ID of their payment. */
export function Buy({ children, activation }: { children: ReactNode; activation: ReactNode }) {
  const address = useAddress();
  const payment = address?.searchParams.get("_ptxn");
  const [found, setFound] = useState<Found>();
  const [paidBy, setPaidBy] = useState("");
  // The button stays in the page during the next attempt, so that it keeps the keyboard focus.
  const [hasFailed, setFailed] = useState(false);
  const { isSending, problem, click } = useClick();

  const pay = (shop: Shop) =>
    openPayment(shop, payment ? { transactionId: payment } : { items: [{ priceId: shop.personal_price, quantity: 1 }] }, setPaidBy);

  const begin = () =>
    click(async () => {
      const answer = await readShop().catch((failure: unknown) => {
        setFailed(true);
        throw failure;
      });
      setFound(answer);
      // The owner has already chosen the number of seats, so open the checkout immediately.
      if (payment && answer.paddle) await pay(answer.paddle);
    });
  const beginAtOnce = useEffectEvent(begin);
  useEffect(() => {
    if (address) void beginAtOnce();
  }, [address]);

  const shop = found?.paddle;

  function state(): string {
    if (paidBy) {
      return payment
        ? "Thank you for your purchase. The seats will appear in the settings of the dashboard as soon as Paddle has confirmed the payment."
        : `Thank you for your purchase. We will send your license key to ${paidBy} as soon as Paddle has confirmed the payment.`;
    }
    if (!found) return problem ? "" : "Loading the payment options";
    if (shop) return "Our reseller Paddle processes the payment and displays the tax of your country before you pay.";
    return "You cannot buy the full version yet. The button for the payment will appear on this page as soon as the sale starts.";
  }

  return (
    <>
      {!payment && (
        <p>
          The full version of Deriba costs {PERSONAL_PRICE} once. It requires a Mac with Apple silicon. The app requires macOS 26 or later,
          while macOS 13 or later is sufficient for the command line.
        </p>
      )}
      {!payment && (!found || shop) && (
        <p>
          If you downloaded Deriba from the App Store, buy the full version in the app, because the App Store version does not accept the
          license keys that we sell on this website.
        </p>
      )}
      <p role="status">{state()}</p>
      {problem && (
        <p role="alert" className={styles.problem}>
          {problem}
        </p>
      )}
      {!paidBy && (shop || (hasFailed && !found)) && (
        <p>
          <button type="button" className="button main" aria-disabled={isSending} onClick={() => (shop ? click(() => pay(shop)) : begin())}>
            {!shop ? "Try again" : payment ? "Continue to payment" : `Buy for ${PERSONAL_PRICE}`}
          </button>
        </p>
      )}
      {payment ? (
        <p>
          <a href={`/app/settings/?company=${sessionStorage.getItem("deriba.paying_company") ?? ""}#seats`}>Back to Settings</a>
        </p>
      ) : (
        <>
          {children}
          {/* Nobody has a license key before the sale starts. */}
          {(!found || shop) && activation}
        </>
      )}
    </>
  );
}
