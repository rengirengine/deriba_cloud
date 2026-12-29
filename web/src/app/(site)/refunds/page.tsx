import type { Metadata } from "next";
import { TRIAL_DAYS } from "@/prices";

export const metadata: Metadata = {
  title: "Refunds",
  description:
    "Request a refund for Deriba with the link in the receipt from Paddle, or cancel the seats of your company in the dashboard.",
};

export default function RefundsPage() {
  return (
    <>
      <h1>Refunds</h1>
      <p>You can test all features before you pay, for {TRIAL_DAYS} days on your own Mac and for 30 days in a company.</p>

      <h2>Request a refund</h2>
      <p>
        Our reseller Paddle processes the refunds for all purchases on this website. You can request a refund with the link in your receipt,
        or on <a href="https://paddle.net">paddle.net</a> under “Request refund”. If you bought the full version in the App Store, request
        the refund from Apple on <a href="https://reportaproblem.apple.com">reportaproblem.apple.com</a>. If you have a technical problem,
        you can <a href="/support/">contact our support</a> first.
      </p>

      <h2>Cancel the seats of a company</h2>
      <p>
        Owners can cancel the seats in the settings of the dashboard under “Manage payment and invoices”. The canceled seats remain active
        until the end of the paid month.
      </p>
    </>
  );
}
