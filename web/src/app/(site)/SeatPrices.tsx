import { euros, SEAT_PRICE, SEAT_PRICES } from "@/prices";
import styles from "./site.module.css";

/** The prices for companies, on the website and in the dashboard. The base is / or /app/. */
export function SeatPrices({ base }: { base: string }) {
  return (
    <>
      <p className={styles.price}>{euros(SEAT_PRICE)} per seat per month</p>
      <p>One seat includes all features for one Mac, which can be in an office or at the home of an employee.</p>
      <p>
        During the alpha phase, companies can use Deriba free of charge. We will inform the owners of your company by e-mail 30 days before
        this phase ends. Your company then receives a free trial of 30 days and pays only if an owner buys seats.
      </p>

      <h2>Prices by country</h2>
      <table className={styles.table}>
        <caption>Monthly price of one seat</caption>
        <thead>
          <tr>
            <th scope="col">Country</th>
            <th scope="col">Price</th>
          </tr>
        </thead>
        <tbody>
          {SEAT_PRICES.map(({ country, price }) => (
            <tr key={country}>
              <th scope="row">{country}</th>
              <td>{price}</td>
            </tr>
          ))}
          <tr>
            <th scope="row">All other countries</th>
            <td>{euros(SEAT_PRICE)}</td>
          </tr>
        </tbody>
      </table>
      <p>
        If your company requires a large number of seats, <a href={`${base}support/`}>contact us</a> to request a discount.
      </p>

      <h2>Claude or ChatGPT</h2>
      <p>
        The price does not include Claude or ChatGPT, which are optional. If an owner adds the API key of your company, Anthropic or OpenAI
        charges your company directly. The owner can limit the monthly costs in the dashboard.
      </p>

      <h2>End of the trial</h2>
      <p>
        After the end of the trial, you cannot connect additional Macs until an owner buys seats. If your company does not have any seats 14
        days after the end of the trial, its Macs are hidden in the dashboard. Deriba continues to repair their connections and to store
        their measurements, which you can view again as soon as an owner buys seats.
      </p>

      <h2>More Macs than seats</h2>
      <p>
        If your company has more Macs than seats, you have 14 days to buy the missing seats. Afterwards, the Macs that joined last are
        hidden in the dashboard, and you cannot connect additional Macs until an owner has bought the missing seats. We never add seats to
        your subscription automatically.
      </p>

      <h2>Payment</h2>
      <p>
        Owners buy the seats in the settings of the dashboard. Our reseller Paddle processes all payments, displays the tax of your country
        before you pay, and sends the invoices.
      </p>

      <h2>Cancel the seats</h2>
      <p>
        Owners can cancel the seats in the settings of the dashboard under “Manage payment and invoices”. The canceled seats remain active
        until the end of the paid month.
      </p>
    </>
  );
}
