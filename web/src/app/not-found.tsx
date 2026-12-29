import type { Metadata } from "next";
import SiteLayout from "./(site)/layout";

export const metadata: Metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <SiteLayout>
      <h1>Page not found</h1>
      <p>Check the address for typing errors.</p>
      <p>
        <a href="/">Go to the home page</a>
      </p>
    </SiteLayout>
  );
}
