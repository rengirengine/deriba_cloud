import type { Metadata } from "next";
import { PERSONAL_PRICE } from "@/prices";
import { Buy } from "./Buy";

export const metadata: Metadata = {
  title: { absolute: "Buy Deriba" },
  description: `The full version of Deriba for your own Mac costs ${PERSONAL_PRICE} once.`,
};

export default function BuyPage() {
  return (
    <>
      <h1>Buy Deriba</h1>
      <Buy
        activation={
          <>
            <h2>Activate your license</h2>
            <p>
              After the payment, we send you an e-mail with your license key, which begins with DRB1. Open the link in this e-mail on the
              Mac on which you have installed Deriba, or paste the complete key in the settings of Deriba under “Full Version”.
            </p>
            <p>
              If you use the command line, enter <code>deriba license add</code> followed by the key in Terminal. If Deriba is installed for
              all users of the Mac, begin the command with <code>sudo</code>.
            </p>

            <h2>Missing e-mail</h2>
            <p>
              Search your spam folder for the e-mail. If you cannot find it, <a href="/support/">contact our support</a> to receive the key
              again, and include the e-mail address that you entered for the payment.
            </p>
          </>
        }
      >
        <p>
          You can <a href="/downloads/Deriba.dmg">download Deriba</a> and use all features free of charge for 14 days before you decide.
        </p>
        <p>
          On the page <a href="/pricing/">Prices</a>, you can read which features require the full version. If you want your money back
          after the purchase, <a href="/refunds/">request a refund</a>. Macs that are connected to a company do not require a license.
        </p>
      </Buy>
    </>
  );
}
