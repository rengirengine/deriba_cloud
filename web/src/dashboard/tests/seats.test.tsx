import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { PlanInSettings } from "../api";
import { SettingsPage } from "../SettingsPage";
import { aNow, answers, expectAccessible, noteWhereTo, open, thePlan, theSettings } from "./server";

/** Shows the section with this plan. A change of the seats has its effect at once. */
async function show(values: Partial<PlanInSettings>) {
  let plan = thePlan(values);
  const { changes } = answers((path, sent) => {
    if (path === "/api/plan/change") return (plan = thePlan({ ...plan, seats: sent!.seats as number }));
    if (sent) return { address: `https://example.com${path}` };
    return path === "/api/now" ? aNow() : theSettings({ plan });
  });
  open(<SettingsPage />, "/app/settings/");
  return { changes, section: within(await screen.findByRole("region", { name: "Seats" })) };
}

const active = { state: "active", seats: 25, macs_used: 12, renews: "2027-01-26T10:00:00Z", has_invoices: true } as const;
const buttons = (section: { queryAllByRole: typeof screen.queryAllByRole }) =>
  section.queryAllByRole("button").map((button) => button.textContent);
const field = () => screen.getByRole<HTMLInputElement>("spinbutton", { name: "Number of seats" });
/** Appears only while the seats can be canceled. */
const CANCELLATION = /^On the page of our reseller Paddle, .* cancel the seats\./;

async function type(seats: string) {
  await userEvent.clear(field());
  if (seats) await userEvent.type(field(), seats);
}

test("during the alpha, nobody can pay", async () => {
  const { section } = await show({ state: "alpha", seats: null });
  expect(section.getByText(/^Deriba is free/).textContent).toBe(
    "Deriba is free during the alpha and during the subsequent trial of 30 days. We will inform the owners by e-mail 30 days before the alpha ends. You can buy seats in this section as soon as the alpha has ended. After the trial, your company requires one seat per Mac. View the prices",
  );
  expect(section.getByRole("link").getAttribute("href")).toBe("/app/pricing/");
  expect(buttons(section)).toEqual([]);
  await expectAccessible();
});

test("the announced end of the alpha stands in the settings", async () => {
  const { section } = await show({ state: "alpha", seats: null, alpha_ends: "2027-01-26T10:00:00Z" });
  expect(section.getByText(/^Deriba is free/).textContent).toBe(
    "Deriba is free during the alpha, which ends on January 26, 2027, and during the subsequent trial of 30 days. You can buy seats in this section as soon as the alpha has ended. After the trial, your company requires one seat per Mac. View the prices",
  );
});

test("in the trial, an owner chooses the number of seats and goes on to the payment", async () => {
  const { section, changes } = await show({ state: "trial", seats: null, trial_ends: "2027-01-26T10:00:00Z" });
  expect(section.getByText(/^Your company has 84 Macs/).textContent).toBe(
    "Your company has 84 Macs and can use Deriba without paying until the trial ends on January 26, 2027. If you do not buy seats, your Macs are hidden in this dashboard 14 days after the end of the trial. Deriba continues to repair the connections of these Macs and to store their measurements.",
  );
  // The form begins with one seat for each Mac.
  expect([field().value, field().min]).toEqual(["84", "84"]);
  expect(section.getByText("84 seats: €420 per month")).toBeTruthy();
  expect(section.getByText("If you buy seats now, your trial ends and you pay for the first month immediately.")).toBeTruthy();
  await type("250");
  expect(section.getByText("250 seats: €1,250 per month")).toBeTruthy();
  expect(section.getByRole("link", { name: "Contact us" }).getAttribute("href")).toBe("/app/support/");
  await expectAccessible();
  expect(changes()).toEqual([]);
  const left = noteWhereTo();
  await userEvent.click(section.getByRole("button", { name: "Continue to payment" }));
  expect(changes()).toEqual([["POST", "/api/plan/checkout", { company_id: 1, seats: 250 }]]);
  expect(sessionStorage.getItem("deriba.paying_company")).toBe("1");
  await waitFor(() => expect(left).toHaveBeenCalledWith("https://example.com/api/plan/checkout"));
});

test("an owner whose subscription is paused learns that the seats are inactive", async () => {
  const { section } = await show({ state: "ended", seats: 0, ends: null, has_invoices: true });
  expect(section.getByText(/^The seats of your company are no longer active, because Paddle has paused the subscription\./)).toBeTruthy();
});

test("a company without Macs begins with one seat", async () => {
  const { section } = await show({ state: "none", seats: 0, macs_used: 0 });
  expect(section.getByText("The trial of your company has ended.")).toBeTruthy();
  expect(section.getByText("1 seat: €5 per month")).toBeTruthy();
  expect(section.queryByText(/your trial ends/)).toBeNull();
  await type("0");
  expect(section.getByText("Enter a whole number of at least 1.")).toBeTruthy();
});

test("a company without Macs sees the end of its trial", async () => {
  const { section } = await show({ state: "trial", seats: null, macs_used: 0, trial_ends: "2027-01-26T10:00:00Z" });
  expect(section.getByText("Your company can use Deriba without paying until the trial ends on January 26, 2027.")).toBeTruthy();
});

test.each(["", "11", "12.5"])("a company with 12 Macs cannot change to %j seats", async (seats) => {
  const { section } = await show(active);
  await type(seats);
  expect(section.getByText("Enter a whole number of at least 12, because your company requires one seat per Mac.")).toBeTruthy();
  expect(buttons(section)).toEqual(["Manage payment and invoices"]);
});

test("a company cannot order more than 10,000 seats in the form", async () => {
  const { section } = await show(active);
  await type("10000");
  expect(section.getByText("10,000 seats: €50,000 per month")).toBeTruthy();
  await type("10001");
  expect(section.getByText("Contact us if your company requires more than 10,000 seats.")).toBeTruthy();
  expect(buttons(section)).toEqual(["Manage payment and invoices"]);
});

test("a company that pays changes its seats only with a second click", async () => {
  const { section, changes } = await show(active);
  expect(section.getByText("Your company has 12 Macs and 25 seats. Paddle will charge the next month on January 26, 2027.")).toBeTruthy();
  expect(section.getByText(CANCELLATION)).toBeTruthy();
  expect(buttons(section)).toEqual(["Manage payment and invoices"]);
  await type("40");
  fireEvent.submit(field());
  await userEvent.click(section.getByRole("button", { name: "Change seats" }));
  const dialog = within(await screen.findByRole("alertdialog", { name: "Change to 40 seats?" }));
  expect(dialog.getByText(/^Your company will pay €200 per month or the equivalent in your currency\./).textContent).toContain(
    "Paddle immediately charges the difference for the rest of the paid month.",
  );
  expect(changes()).toEqual([]);
  await expectAccessible();
  await userEvent.click(dialog.getByRole("button", { name: "Change seats" }));
  expect(changes()).toEqual([["POST", "/api/plan/change", { company_id: 1, seats: 40 }]]);
  expect(await section.findByText(/^Your company has 12 Macs and 40 seats\./)).toBeTruthy();
  expect(section.queryByText(/as soon as Paddle has confirmed/)).toBeNull();
  await type("20");
  await userEvent.click(section.getByRole("button", { name: "Change seats" }));
  expect((await screen.findByRole("alertdialog", { name: "Change to 20 seats?" })).textContent).toContain(
    "Paddle immediately credits the difference for the rest of the paid month.",
  );
});

test("until Paddle confirms the change, the section says so", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let plan = thePlan(active);
  answers((path, sent) => (sent ? {} : path === "/api/now" ? aNow() : theSettings({ plan })));
  open(<SettingsPage />, "/app/settings/");
  await screen.findByText("25 seats: €125 per month");
  fireEvent.change(field(), { target: { value: "40" } });
  fireEvent.click(screen.getByRole("button", { name: "Change seats" }));
  fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Change seats" }));
  expect(await screen.findByText("The number of seats will change as soon as Paddle has confirmed the change.")).toBeTruthy();
  plan = thePlan({ ...active, seats: 40 });
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(screen.getByText(/^Your company has 12 Macs and 40 seats\./)).toBeTruthy();
  expect(screen.queryByText(/as soon as Paddle has confirmed/)).toBeNull();
});

test("a company with too few seats sees the number that it requires", async () => {
  const { section } = await show({ ...active, seats: 10 });
  expect(field().value).toBe("12");
  expect(section.getByText("12 seats: €60 per month")).toBeTruthy();
  expect(buttons(section)).toEqual(["Manage payment and invoices", "Change seats"]);
});

test("a payment that arrives while the page is open fills in the paid seats", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let plan = thePlan({ state: "trial", seats: null, macs_used: 20, trial_ends: "2027-01-26T10:00:00Z" });
  answers((path) => (path === "/api/now" ? aNow() : theSettings({ plan })));
  open(<SettingsPage />, "/app/settings/");
  await screen.findByText("20 seats: €100 per month");
  plan = thePlan({ ...active, seats: 30, macs_used: 20 });
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(field().value).toBe("30");
  expect(screen.queryByRole("button", { name: "Change seats" })).toBeNull();
});

test("the invoices are at Paddle", async () => {
  const { section, changes } = await show({ ...active, renews: null, ends: "2027-01-26T10:00:00Z" });
  expect(
    section.getByText(/You have canceled the seats, which remain active until January 26, 2027\. Afterwards, you can buy new seats\.$/),
  ).toBeTruthy();
  expect(section.queryByRole("spinbutton")).toBeNull();
  expect(section.queryByText(CANCELLATION)).toBeNull();
  const left = noteWhereTo();
  await userEvent.click(section.getByRole("button", { name: "Manage payment and invoices" }));
  expect(changes()).toEqual([["POST", "/api/plan/portal", { company_id: 1 }]]);
  await waitFor(() => expect(left).toHaveBeenCalledWith("https://example.com/api/plan/portal"));
});

test("a late payment comes before every other choice", async () => {
  const notice = "The last payment for the seats of Example failed. Check the payment method below.";
  const { section } = await show({ ...active, state: "past_due", notice });
  expect(section.getByText(notice)).toBeTruthy();
  expect(section.queryByRole("spinbutton")).toBeNull();
  expect(buttons(section)).toEqual(["Manage payment and invoices"]);
});

test("after the end of the seats, the section says what follows, and offers new ones", async () => {
  const notice =
    "The Macs of Example are hidden in the dashboard because the company does not have any seats. Deriba continues to repair the connections of these Macs and to store their measurements. Buy seats below to see the Macs again.";
  const { section } = await show({ state: "ended", seats: 0, ends: "2027-01-26T10:00:00Z", has_invoices: true, notice });
  expect(section.getByText("The seats of your company ended on January 26, 2027. Your company has 84 Macs without a seat.")).toBeTruthy();
  expect(section.getByText(notice)).toBeTruthy();
  // The old invoices stay at Paddle.
  expect(buttons(section)).toEqual(["Manage payment and invoices", "Continue to payment"]);
});

test("the invoices remain available after a cancellation during the trial", async () => {
  const { section } = await show({ state: "trial", seats: null, trial_ends: "2027-01-26T10:00:00Z", has_invoices: true });
  expect(buttons(section)).toEqual(["Manage payment and invoices", "Continue to payment"]);
  expect(section.queryByText(CANCELLATION)).toBeNull();
});

test("the link on the overview leads to the seats", async () => {
  const scrolled = vi.fn();
  Element.prototype.scrollIntoView = function () {
    scrolled(this.id);
  };
  answers((path) => (path === "/api/now" ? aNow() : theSettings()));
  open(<SettingsPage />, "/app/settings/?company=1#seats");
  // React scrolls only after it has shown the section.
  await waitFor(() => expect(scrolled.mock.calls).toEqual([["seats"]]));
  expect(document.activeElement?.id).toBe("seats");
});
