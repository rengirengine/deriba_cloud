import type { Metadata } from "next";
import { euros, SEAT_PRICE } from "@/prices";
import { SeatPrices } from "../../SeatPrices";

export const metadata: Metadata = {
  title: "Prices for companies",
  description: `Deriba costs ${euros(SEAT_PRICE)} per seat and month for companies. One seat covers one Mac. The alpha version is free of charge.`,
};

export default function PricesForCompaniesPage() {
  return (
    <>
      <h1>Prices for companies</h1>
      <SeatPrices base="/" />
      <p>
        <a className="button main" href="/app/">
          Create an account for your company
        </a>
      </p>
      <p>
        If you use Deriba only on your own Mac, read <a href="/pricing/">what the full version for one person costs</a>.
      </p>
    </>
  );
}
