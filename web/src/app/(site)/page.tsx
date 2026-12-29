import type { Metadata } from "next";
import { PERSONAL_PRICE, TRIAL_DAYS } from "@/prices";
import styles from "./home.module.css";
import { Rows } from "./Rows";

export const metadata: Metadata = {
  title: { absolute: "Deriba repairs the internet connection of your Mac with AI" },
  description: "Deriba is a Mac app that finds the cause of connection problems and repairs them with Claude or ChatGPT integration.",
};

const PROBLEMS = [
  ["Interrupted Wi-Fi connection", "Deriba restarts Wi-Fi and checks whether your Mac is online again."],
  [
    "Unreachable websites",
    "If the server that your Mac uses to find websites is not responding, Deriba uses another server until your usual one responds again.",
  ],
  [
    "Missing sign-in page in hotels and cafés",
    "Deriba recognizes that the Wi-Fi network requires a sign-in and can open the page in your browser.",
  ],
  ["VPN without internet access", "If the internet is available without the VPN, Deriba offers to disconnect it."],
  [
    "Slow or unstable connection",
    "From its measurements, Deriba determines whether your Wi-Fi, your router or your internet provider causes the problem.",
  ],
  [
    "Outage of your internet provider",
    "Deriba confirms that the problem lies outside of your home. You can send a report with the times of the outage to the provider.",
  ],
];

const ON_YOUR_MAC = [
  [
    "Repairs",
    "Before Deriba changes a setting, it explains the consequences and asks for your permission. If the repair does not solve the problem, Deriba restores the previous setting. You can also undo the change yourself, or allow Deriba to make most of the repairs automatically in the future.",
  ],
  [
    "Measurements",
    "Deriba measures your connection in the background, even while the app is closed. After an interruption, you can see when it began and ended, and what probably caused it.",
  ],
  [
    "Questions",
    "You can ask in your own words why your connection is slow. Apple Intelligence answers on your Mac without additional costs. If you prefer Claude or ChatGPT, you can connect one of them with a key from Anthropic or OpenAI, which charges you for the answers. The repairs do not require any of these services. After the free trial, you can ask questions only with the full version.",
  ],
];

export default function HomePage() {
  return (
    <div className={styles.home}>
      <section className={styles.start}>
        <h1>Deriba repairs the internet connection of your Mac with AI</h1>
        <p className={styles.lead}>
          Deriba is a Mac app that finds the cause of connection problems and repairs them with Claude or ChatGPT integration. If the
          problem lies with your router or your internet provider, the app explains what you can do.
        </p>
        <div className={styles.buttons}>
          <a className="button main" href="/downloads/Deriba.dmg">
            Download for Mac
          </a>
          <a className="button" href="/pricing/">
            See the price
          </a>
        </div>
        <p className="secondary">
          You can use all features of Deriba free of charge for {TRIAL_DAYS} days without an account. Afterwards, the full version costs{" "}
          {PERSONAL_PRICE} once. Without it, you can still view the measurements of the last 24 hours and start repairs yourself. Deriba
          requires macOS 26 or later and Apple silicon.
        </p>
        {/* eslint-disable-next-line @next/next/no-img-element -- Images are not optimized in a static export. */}
        <img
          className={styles.app}
          src="/app.webp"
          width={760}
          height={238}
          alt="The Deriba window during a problem. It reads: Your Mac cannot reach the router over Wi-Fi. Below are the buttons Restart Wi-Fi and Show Reasons, a text field for questions and instructions to AI, and the latest repair: Deriba restarted Wi-Fi. The connection returned after 14 seconds."
        />
      </section>

      <section>
        <h2>Common connection problems</h2>
        <Rows rows={PROBLEMS} />
      </section>

      <section>
        <h2>Deriba on your Mac</h2>
        <Rows rows={ON_YOUR_MAC}>
          <dt>Privacy</dt>
          <dd>
            Deriba does not record the websites that you visit. The measurements remain on your Mac unless you connect the Mac to your
            company or use Claude or ChatGPT. <a href="/privacy/">Read which data Deriba stores and sends</a>
          </dd>
        </Rows>
      </section>

      <section className={styles.text}>
        <h2>Deriba for companies</h2>
        <p>
          In the dashboard of Deriba, your IT team can see the connection problems of all Macs of your company and repair them remotely.{" "}
          <a href="/companies/">Read about Deriba for companies</a>
        </p>
      </section>
    </div>
  );
}
