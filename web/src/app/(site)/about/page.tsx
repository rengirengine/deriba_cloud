import type { Metadata } from "next";
import { Operator } from "../Operator";

export const metadata: Metadata = {
  title: "About Deriba",
  description: "Deriba monitors the internet connection of your Mac, determines the causes of problems and offers repairs.",
};

export default function AboutPage() {
  return (
    <>
      <h1>About Deriba</h1>
      <p>
        Deriba monitors the internet connection of your Mac, determines the causes of problems and offers the repairs that are listed on the
        page <a href="/help/repairs/">Repairs</a>. It changes network settings only with your permission or the permission of your company,
        and restores the previous settings if a repair does not solve the problem.
      </p>
      <p>Deriba cannot repair defective routers or end an outage of your internet provider.</p>

      <h2>Your account and your data</h2>
      <p>
        You can delete your account in the settings of the dashboard. If you are the last owner of a company, make another member an owner
        or delete the company first. Owners can delete a company with all its data. If the company has paid seats, they have to cancel the
        seats and wait until the paid month has ended.
      </p>
      <p>
        On the page <a href="/privacy/">Privacy</a>, you can read which data Deriba stores and sends, and when we delete it.
      </p>

      <h2>Contact</h2>
      <Operator />
    </>
  );
}
