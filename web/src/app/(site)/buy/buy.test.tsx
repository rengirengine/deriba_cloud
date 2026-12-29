import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import type { Shop } from "@/paddle";
import { answers, later, refused } from "@/dashboard/tests/server";
import SiteLayout from "../layout";
import BuyPage from "./page";

const PROGRAM = "https://cdn.paddle.com/paddle/v2/paddle.js";
const paddle: Shop = { token: "test_1", environment: "sandbox", personal_price: "pri_1" };
const shop = (values: object = {}) => ({ paddle, ...values });
const program = () => document.querySelector<HTMLScriptElement>(`script[src="${PROGRAM}"]`);

/** A replacement for Paddle that records the requests of the page. The test completes the payment. */
function fakePaddle() {
  const fake = { Environment: { set: vi.fn() }, Initialize: vi.fn(), Checkout: { open: vi.fn() } };
  const finish = (name: string) =>
    fake.Initialize.mock.calls[0]![0].eventCallback({ name, data: { customer: { email: "anna@example.com" } } });
  const arrive = () =>
    act(async () => {
      window.Paddle = fake;
      program()!.dispatchEvent(new Event("load"));
    });
  return { ...fake, arrive, finish };
}

function show(address = "/buy/") {
  history.replaceState(null, "", address);
  return render(<BuyPage />, { wrapper: SiteLayout });
}

async function expectAccessible() {
  const { violations } = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
  expect(violations).toEqual([]);
}

beforeEach(() => vi.stubGlobal("matchMedia", () => ({ matches: false })));
afterEach(() => {
  delete window.Paddle;
  document.head.replaceChildren();
});

test("while nobody can buy, the page says so, and Paddle learns nothing of the visit", async () => {
  answers(() => shop({ paddle: null }));
  show();
  expect((await screen.findByText(/^You cannot buy the full version yet/)).getAttribute("role")).toBe("status");
  expect(screen.queryByRole("button")).toBeNull();
  expect(program()).toBeNull();
  expect(screen.queryByRole("heading", { name: "Activate your license" })).toBeNull();
  expect(screen.getByRole("link", { name: "download Deriba" })).toBeTruthy();
  await expectAccessible();
});

test("a person buys one license, and learns where the key arrives", async () => {
  answers(() => shop());
  const { arrive, finish, ...fake } = fakePaddle();
  show();
  const button = await screen.findByRole("button", { name: "Buy for $19.99" });
  expect(screen.getByRole("heading", { name: "Activate your license" })).toBeTruthy();
  await expectAccessible();
  // The page must not contact Paddle before a payment.
  expect(program()).toBeNull();
  await userEvent.dblClick(button);
  expect(document.querySelectorAll(`script[src="${PROGRAM}"]`)).toHaveLength(1);
  await arrive();
  expect(fake.Environment.set).toHaveBeenCalledWith("sandbox");
  expect(fake.Initialize.mock.calls[0]![0]).toMatchObject({ token: "test_1", checkout: { settings: { theme: "light" } } });
  expect(fake.Checkout.open.mock.calls).toEqual([[{ items: [{ priceId: "pri_1", quantity: 1 }] }]]);

  // After closing the form, users can open it again without loading the script a second time.
  act(() => finish("checkout.closed"));
  await userEvent.click(button);
  expect(fake.Checkout.open).toHaveBeenCalledTimes(2);
  expect(fake.Initialize).toHaveBeenCalledTimes(1);

  act(() => finish("checkout.completed"));
  expect(screen.getByText(/^Thank you for your purchase\. We will send your license key to anna@example\.com/).getAttribute("role")).toBe(
    "status",
  );
  expect(screen.queryByRole("button")).toBeNull();
});

test("the payment of a company opens by itself", async () => {
  answers(() => shop({ paddle: { ...paddle, environment: "production" } }));
  const { arrive, finish, ...fake } = fakePaddle();
  sessionStorage.setItem("deriba.paying_company", "2");
  show("/buy/?_ptxn=txn_1");
  await screen.findByRole("button", { name: "Continue to payment" });
  await arrive();
  expect(fake.Environment.set).not.toHaveBeenCalled();
  expect(fake.Checkout.open.mock.calls).toEqual([[{ transactionId: "txn_1" }]]);
  expect(screen.queryByText(/\$19\.99/)).toBeNull();
  await expectAccessible();
  act(() => finish("checkout.completed"));
  expect(screen.getByText(/^Thank you for your purchase\. The seats will appear in the settings of the dashboard/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Back to Settings" }).getAttribute("href")).toBe("/app/settings/?company=2#seats");
});

test("a blocked form says why, and a second try can work", async () => {
  answers(() => shop());
  const { arrive, Checkout } = fakePaddle();
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Buy for $19.99" }));
  await act(async () => program()!.dispatchEvent(new Event("error")));
  expect(screen.getByRole("alert").textContent).toMatch(/^The payment form of Paddle did not load\./);
  await userEvent.click(screen.getByRole("button", { name: "Buy for $19.99" }));
  await arrive();
  expect(Checkout.open).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("alert")).toBeNull();
});

test("without an answer of the server, the page can try again", async () => {
  let isDown = true;
  const waiting = later<unknown>();
  answers(() => (isDown ? refused(500, {}) : waiting.promise));
  show();
  expect((await screen.findByRole("alert")).textContent).toBe("The server is not responding. Try again in a minute.");
  isDown = false;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  await act(async () => waiting.resolve(shop()));
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Buy for $19.99" }));
});
