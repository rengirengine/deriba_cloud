import type { Metadata } from "next";
import { Measurements, StorageByProviders } from "../../(site)/PrivacyOfMac";

export const metadata: Metadata = {
  title: "Privacy of the App Store app",
  description: "Deriba measures your internet connection. We do not receive any data from Deriba if you downloaded it from the App Store.",
};

export default function PrivacyOfAppStoreAppPage() {
  return (
    <>
      <h1>Privacy</h1>
      <p>
        Deriba measures your internet connection. It does not record your visited websites, and it does not contain advertising or
        analytics. We do not receive any data from Deriba if you downloaded it from the App Store.
      </p>

      <h2>On your Mac</h2>
      <Measurements />

      <h2>Questions to a language model</h2>
      <p>
        Apple’s language model runs on your Mac. Deriba can also use Claude, a service of Anthropic, or ChatGPT, a service of OpenAI, if you
        add your own API key. Your Mac then contacts the service directly and sends the question, the previous question with its answer, the
        checks and measurements of the connection, the latest problems and repairs, and the permissions that you gave to Deriba. Anthropic
        and OpenAI are companies in the United States.
      </p>
      <p>
        Deriba replaces IP addresses and the names of your Mac, your VPNs, your proxies and the measured servers with placeholders. It
        cannot recognize other names. For example, the service receives the name of a person whom you mention in your question.
      </p>
      <p>
        If you have connected Claude or ChatGPT, Deriba also asks the service automatically for an explanation when it finds a problem that
        it cannot repair. To disconnect the service, open the settings of Deriba, select General, and choose Disconnect next to Claude or
        ChatGPT. You can also delete the API key in your Anthropic or OpenAI account.
      </p>
      <StorageByProviders />

      <h2>Purchases</h2>
      <p>Apple processes the purchases in the app and does not inform us of your name or your payment details.</p>

      <h2>Your messages to us</h2>
      <p>
        We use your message and your e-mail address only to answer you. If you want us to delete them,{" "}
        <a href="/app-store/support/">contact our support</a>.
      </p>

      <h2>Delete your data</h2>
      <p>
        Choose Stop Recording in the Recording menu, and quit Deriba. Then open the folder Library in your home folder, open Group
        Containers, and delete the folder whose name ends with “.deriba”. Deriba stores all measurements and the settings for the recording
        in this folder.
      </p>
      <p className="secondary">Last updated: December 29, 2026</p>
    </>
  );
}
