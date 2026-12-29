/** The checkout of Paddle. Paddle does not allow copies of this script, and the security policy permits it only on /buy/. */
const PROGRAM = "https://cdn.paddle.com/paddle/v2/paddle.js";

/** The Paddle settings from the server. The token is public. */
export interface Shop {
  token: string;
  environment: "sandbox" | "production";
  personal_price: string;
}

type Wanted = { items: { priceId: string; quantity: number }[] } | { transactionId: string };

interface Paddle {
  Environment: { set: (name: "sandbox") => void };
  Initialize: (options: {
    token: string;
    checkout: { settings: { theme: "light" | "dark" } };
    eventCallback: (event: { name: string; data?: { customer: { email: string } } }) => void;
  }) => void;
  Checkout: { open: (wanted: Wanted) => void };
}

declare global {
  interface Window {
    Paddle?: Paddle;
  }
}

/** Loads the script when the first payment starts, so that Paddle does not learn about visits to the page. */
export async function openPayment(shop: Shop, wanted: Wanted, onPaid: (email: string) => void) {
  if (!window.Paddle) {
    await load();
    if (shop.environment === "sandbox") window.Paddle!.Environment.set("sandbox");
    window.Paddle!.Initialize({
      token: shop.token,
      checkout: { settings: { theme: matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light" } },
      eventCallback: ({ name, data }) => {
        if (name === "checkout.completed") onPaid(data!.customer.email);
      },
    });
  }
  window.Paddle!.Checkout.open(wanted);
}

const load = () =>
  new Promise<void>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = PROGRAM;
    script.onload = () => resolve();
    script.onerror = () => {
      script.remove();
      reject(new Error("The payment form of Paddle did not load. If you use a content blocker, turn it off for this page and try again."));
    };
    document.head.append(script);
  });
