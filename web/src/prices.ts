/** The full version for one Mac, paid once. */
export const PERSONAL_PRICE = "$19.99";

/** The CLI and the app enforce this trial. */
export const TRIAL_DAYS = 14;

/** One seat for one month, in euros. Paddle must contain the same amounts (docs/RUNNING.md). */
export const SEAT_PRICE = 5;

/** The equivalents at the reference rates of the European Central Bank of December 24, 2026. */
export const SEAT_PRICES = [
  { country: "United States", price: "$5.35" },
  { country: "United Kingdom", price: "£4.19" },
  { country: "Australia", price: "A$8.21" },
  { country: "Canada", price: "C$7.68" },
];

/** Such as €1,250. */
export const euros = (amount: number) => `€${amount.toLocaleString("en-US")}`;
