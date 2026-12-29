import type { Metadata } from "next";
import { Operator } from "../../(site)/Operator";

export const metadata: Metadata = {
  title: "Support for the App Store app",
  description: "Contact our support, restore the purchase of the full version, or remove Deriba from your Mac.",
};

export default function SupportOfAppStoreAppPage() {
  return (
    <>
      <h1>Support</h1>

      <h2>Contact us</h2>
      <p>
        Write us an e-mail if you have a question or a problem. Describe what you did and what happened afterwards, and include the versions
        of Deriba and macOS on your Mac.
      </p>
      <Operator />

      <h2>Empty graphs</h2>
      <p>
        Choose Start Recording in the Recording menu. Deriba displays the first measurements after about two minutes. If the graphs are
        still empty after this time, macOS probably blocks the measurements in your local network. Open System Settings, select Privacy
        &amp; Security and then Local Network, and turn on Deriba.
      </p>

      <h2>Previous purchases</h2>
      <p>
        Open the settings of Deriba, select General, and choose “Buy…” or “Try or Buy…” next to Full Version. In the window that opens,
        choose Restore Purchases. Your Mac must use the same Apple Account with which you bought the full version.
      </p>
      <p>
        If you want your money back, request a refund from Apple on <a href="https://reportaproblem.apple.com">reportaproblem.apple.com</a>.
      </p>

      <h2>Remove Deriba</h2>
      <p>
        Choose Stop Recording in the Recording menu, quit Deriba, and move the app from the Applications folder to the Trash. Your
        measurements remain on the Mac until you delete them as described on the <a href="/app-store/privacy/">privacy page</a>.
      </p>
    </>
  );
}
