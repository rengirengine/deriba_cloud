import { render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import { readdirSync, readFileSync } from "node:fs";
import type { ReactNode } from "react";
import DashboardLayout from "@/app/(dashboard)/layout";
import PricesInDashboardPage from "@/app/(dashboard)/app/pricing/page";
import PrivacyInDashboardPage from "@/app/(dashboard)/app/privacy/page";
import SupportInDashboardPage from "@/app/(dashboard)/app/support/page";
import { PAGES } from "@/wiki/pages";
import { WikiPage } from "@/wiki/WikiPage";

const addresses = () => screen.getAllByRole("link").map((link) => link.getAttribute("href")!);

/** The website has another header, so links to its pages would look like a sign-out. */
const expectOnlyDashboard = () => expect(addresses().filter((address) => /^\/(?!app\/|card\/)/.test(address))).toEqual([]);

test.each<[string, ReactNode]>([
  ["Support", <SupportInDashboardPage key="support" />],
  ["Privacy", <PrivacyInDashboardPage key="privacy" />],
  ["Prices", <PricesInDashboardPage key="prices" />],
])("the page %s of the dashboard is accessible and keeps people in the dashboard", async (name, page) => {
  const { container } = render(<DashboardLayout>{page}</DashboardLayout>);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(name);
  const footer = within(screen.getByRole("contentinfo"));
  expect(footer.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/app/support/", "/app/pricing/", "/app/privacy/"]);
  expectOnlyDashboard();
  const { violations } = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  expect(violations).toEqual([]);
});

test("the help pages in the dashboard link only to pages of the dashboard", () => {
  for (const { name } of PAGES) {
    const { unmount } = render(<WikiPage name={name} base="/app/help/" />);
    expectOnlyDashboard();
    unmount();
  }
});

test("the texts of the dashboard link only to pages of the dashboard", () => {
  const files = readdirSync("src/dashboard").filter((file) => file.endsWith(".tsx"));
  const links = files.flatMap((file) =>
    [...readFileSync(`src/dashboard/${file}`, "utf8").matchAll(/href="(\/[^"]*)"/g)].map((match) => match[1]!),
  );
  expect(links.length).toBeGreaterThan(5);
  expect(links.filter((address) => !/^\/(app|card|api|downloads)\//.test(address))).toEqual([]);
});
