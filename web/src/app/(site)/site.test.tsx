import { spawnSync } from "node:child_process";
import { cpSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import type { ReactNode } from "react";
import { euros, PERSONAL_PRICE, SEAT_PRICE, SEAT_PRICES } from "@/prices";
import { PAGES } from "@/wiki/pages";
import MacLayout from "../app-store/layout";
import PrivacyOfAppStoreAppPage from "../app-store/privacy/page";
import SupportOfAppStoreAppPage from "../app-store/support/page";
import NotFound from "../not-found";
import AboutPage from "./about/page";
import BuyPage from "./buy/page";
import CompaniesPage from "./companies/page";
import PricesForCompaniesPage from "./companies/pricing/page";
import SiteLayout from "./layout";
import HomePage from "./page";
import PricingPage from "./pricing/page";
import PrivacyPage from "./privacy/page";
import RefundsPage from "./refunds/page";
import SupportPage from "./support/page";

const operator = vi.hoisted(() => ({ name: "", address: "", email: "" }));
vi.mock("../../../operator.json", () => ({ default: operator }));

const show = (page: ReactNode) => render(<SiteLayout>{page}</SiteLayout>);
const addressOf = (name: string) => screen.getByRole("link", { name }).getAttribute("href");

beforeEach(() => Object.assign(operator, { name: "", address: "", email: "" }));

test.each([
  ["home", <HomePage key="home" />],
  ["privacy", <PrivacyPage key="privacy" />],
  ["support", <SupportPage key="support" />],
  ["prices", <PricingPage key="prices" />],
  ["buy", <BuyPage key="buy" />],
  ["about", <AboutPage key="about" />],
  ["companies", <CompaniesPage key="companies" />],
  ["prices for companies", <PricesForCompaniesPage key="prices-for-companies" />],
  ["refunds", <RefundsPage key="refunds" />],
])("the page %s is accessible", async (_, page) => {
  const { container } = show(page);
  // jsdom does not calculate colors.
  const { violations } = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  expect(violations).toEqual([]);
  expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  const footer = within(screen.getByRole("contentinfo"));
  const links = footer.getAllByRole("link").map((link) => link.getAttribute("href"));
  expect(links).toEqual(["/help/", "/pricing/", "/companies/", "/support/", "/privacy/", "/refunds/", "/about/"]);
  expect(addressOf("Skip to content")).toBe(`#${screen.getByRole("main").id}`);
});

// Apple rejects apps that link to another way to buy them.
test.each([
  ["privacy", <PrivacyOfAppStoreAppPage key="privacy" />],
  ["support", <SupportOfAppStoreAppPage key="support" />],
])("the page %s of the App Store app is accessible and does not lead to the shop", async (_, page) => {
  Object.assign(operator, { name: "Example Ltd", address: "1 Example Street", email: "help@example.com" });
  const { container } = render(<MacLayout>{page}</MacLayout>);
  const { violations } = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  expect(violations).toEqual([]);
  const links = screen.getAllByRole("link").map((link) => link.getAttribute("href")!);
  const allowed =
    /^(\/app-store\/(support|privacy)\/|mailto:help@example\.com|https:\/\/(platform\.claude\.com\/docs\/.*|developers\.openai\.com\/api\/docs\/.*|reportaproblem\.apple\.com))$/;
  expect(links.filter((link) => !allowed.test(link))).toEqual([]);
  expect(container.textContent).not.toMatch(/Paddle|license key|\$|website version/i);
});

test("the page for wrong addresses links to the home page", () => {
  render(<NotFound />);
  expect(addressOf("Go to the home page")).toBe("/");
});

test("the home page has one main button, and it downloads the app", () => {
  const { container } = show(<HomePage />);
  expect(addressOf("Download for Mac")).toBe("/downloads/Deriba.dmg");
  expect(addressOf("See the price")).toBe("/pricing/");
  expect(container.querySelectorAll(".button.main")).toHaveLength(1);
});

test("the home page addresses one person, and names the price", () => {
  const { container } = show(<HomePage />);
  expect(container.textContent).not.toMatch(/alpha|seat|employee/i);
  expect(
    screen.getByText(/free of charge for 14 days without an account\. Afterwards, the full version costs \$19\.99 once\./),
  ).toBeTruthy();
  expect(addressOf("Read about Deriba for companies")).toBe("/companies/");
});

test("the page for companies mentions the alpha and the price of a seat, and leads to the sign-in", () => {
  const { container } = show(<CompaniesPage />);
  expect(container.textContent?.match(/alpha/gi)).toHaveLength(1);
  expect(screen.getByText(/After this phase, companies will pay €5 per month for each Mac\./)).toBeTruthy();
  expect(container.textContent).not.toContain(PERSONAL_PRICE);
  expect(addressOf("Create an account for your company")).toBe("/app/");
  expect(container.querySelectorAll(".button.main")).toHaveLength(1);
});

test("the page Prices contains only the price for one person, and says which features remain free", () => {
  const { container } = show(<PricingPage />);
  expect(screen.getByText("$19.99 once")).toBeTruthy();
  expect(container.textContent).not.toContain("€");
  expect(addressOf("See the prices for companies")).toBe("/companies/pricing/");
  const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1);
  const locked = rows.filter((row) => row.children[1]!.textContent === "No").map((row) => row.children[0]!.textContent);
  expect(locked).toHaveLength(5);
  // The help page about the installation lists the same features.
  const { blocks } = PAGES.find(({ name }) => name === "install")!;
  const afterHeading = blocks.slice(blocks.findIndex((block) => block.kind === "heading" && block.id === "license"));
  const list = afterHeading.find((block) => block.kind === "list");
  expect(list?.items).toHaveLength(locked.length);
});

test("the page for companies shows one price per seat, also in dollars and pounds", () => {
  show(<PricesForCompaniesPage />);
  expect(screen.getByText("€5 per seat per month")).toBeTruthy();
  const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1);
  expect(rows.map((row) => [...row.children].map((cell) => cell.textContent))).toEqual([
    ["United States", "$5.35"],
    ["United Kingdom", "£4.19"],
    ["Australia", "A$8.21"],
    ["Canada", "C$7.68"],
    ["All other countries", "€5"],
  ]);
  expect(addressOf("contact us")).toBe("/support/");
});

test("Paddle receives the prices of the website", () => {
  const steps = readFileSync("../docs/RUNNING.md", "utf8");
  for (const price of [PERSONAL_PRICE, `${euros(SEAT_PRICE)}.00 per month`, ...SEAT_PRICES.map(({ price }) => price)])
    expect(steps).toContain(price);
});

test("the privacy page and the server agree on the retention periods", () => {
  show(<PrivacyPage />);
  const days = (file: string, name: string) =>
    Number(new RegExp(`^${name} = (\\d+)$`, "m").exec(readFileSync(`../server/fleet/${file}.py`, "utf8"))![1]);
  const written = Object.fromEntries(
    within(screen.getByRole("table"))
      .getAllByRole("row")
      .map((row) => [...row.children].map((cell) => cell.textContent)),
  );
  expect(written).toMatchObject({
    "Packet loss and round-trip time per minute": `${days("jobs", "KEPT_DAYS_OF_MINUTES")} days`,
    "Packet loss and round-trip time per hour, problems and repairs": `${days("jobs", "KEPT_DAYS_OF_HOURS") / 365} years`,
    "Tasks for Claude Code and Codex, with their results": `${days("tasks", "KEPT_DAYS")} days`,
    "Activity log of the company, with the e-mail addresses of the people who made a change or whom it concerned": `${days("roles", "KEPT_DAYS") / 365} year`,
  });
});

test("the page Privacy says how long the server stores the address of an invited person", () => {
  show(<PrivacyPage />);
  const row = screen.getByRole("cell", { name: "E-mail addresses of invited people" }).parentElement!;
  // The activity log contains sentences such as "Invited tom@example.com with the role Viewer."
  expect(row.children[1]!.textContent).toBe("until they answer or the company withdraws the invitation, and 1 year in the activity log");
});

test("the page Privacy describes what a company sees of a Mac at home", () => {
  show(<PrivacyPage />);
  expect(screen.getByText(/^All reports contain/).textContent).toContain(
    "From the time of the last report, your company can see whether the Mac is on.",
  );
  expect(screen.getByText(/^At your home, the reports contain/).textContent).toContain(
    "the days on which problems and repairs occurred. The time is included only for repairs that your company started.",
  );
  expect(screen.getByText(/^Deriba treats a location as a home/).textContent).toContain(
    "its reports always contain the same details as in an office.",
  );
});

test.each([SupportPage, AboutPage, SupportOfAppStoreAppPage])(
  "the page contains the contact details, or says that they are missing",
  (Page) => {
    const { unmount } = show(<Page />);
    expect(screen.getByText(/^We will publish our contact details here/)).toBeTruthy();
    unmount();
    Object.assign(operator, { name: "Example Ltd", address: "1 Example Street\nExample Town", email: "help@example.com" });
    show(<Page />);
    expect(screen.queryByText(/^We will publish/)).toBeNull();
    expect(addressOf("help@example.com")).toBe("mailto:help@example.com");
  },
);

test("the pages do not contain notes to the authors", () => {
  const folders = ["src/app/(site)", "src/app/app-store"];
  const files = folders.flatMap((folder) =>
    (readdirSync(folder, { recursive: true }) as string[])
      .filter((file) => /^(?!.*\.test\.).*\.tsx$/.test(file))
      .map((file) => join(folder, file)),
  );
  expect(files.length).toBeGreaterThan(8);
  for (const file of files) {
    expect(readFileSync(file, "utf8"), file).not.toMatch(/\b(TODO|vague|still open)\b/i);
  }
});

test("the release check fails without contact details", () => {
  const folder = mkdtempSync(join(tmpdir(), "deriba-"));
  cpSync("scripts", join(folder, "scripts"), { recursive: true });
  const check = (content: object) => {
    writeFileSync(join(folder, "operator.json"), JSON.stringify(content));
    return spawnSync("node", [join(folder, "scripts/check-release.mjs")], { encoding: "utf8" });
  };
  expect(check({ name: "Example Ltd", address: " ", email: "" })).toMatchObject({
    status: 1,
    stderr: expect.stringContaining("Missing: address, email."),
  });
  expect(check({ name: "Example Ltd", address: "1 Example Street", email: "help@example.com" })).toMatchObject({ status: 0, stderr: "" });
  rmSync(folder, { recursive: true });
});
