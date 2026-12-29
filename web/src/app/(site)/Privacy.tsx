import { Measurements, StorageByProviders } from "./PrivacyOfMac";
import styles from "./site.module.css";

const RETENTION = [
  ["Packet loss and round-trip time per minute", "30 days"],
  ["Packet loss and round-trip time per hour, problems and repairs", "2 years"],
  ["Tasks for Claude Code and Codex, with their results", "30 days"],
  ["Activity log of the company, with the e-mail addresses of the people who made a change or whom it concerned", "1 year"],
  ["Requests for permission to make a repair, the decisions, and explanations of problems by Claude or ChatGPT", "2 years"],
  ["Names, users, models and versions of removed Macs", "2 years after the removal"],
  [
    "Names, users, models and versions of all connected Macs, rules for repairs, number of seats, and daily statistics without names",
    "until an owner deletes the company",
  ],
  ["Accounts", "until the person deletes the account"],
  ["E-mail addresses of people who requested a sign-in code but did not enter it", "1 day"],
  ["E-mail addresses of invited people", "until they answer or the company withdraws the invitation, and 1 year in the activity log"],
  ["Backups of the database", "14 days"],
];

/** The privacy page of the website and of the dashboard. The base is / or /app/. */
export function Privacy({ base }: { base: string }) {
  return (
    <>
      <h1>Privacy</h1>
      <p>
        Deriba measures your internet connection. It does not record your visited websites. We do not use your data for advertising or
        analytics. If you use Deriba only on your own Mac, we do not receive any data.
      </p>

      <h2>On your own Mac</h2>
      <Measurements />
      <p>
        If your DNS server is inaccessible, Deriba can temporarily use the DNS server of Cloudflare or Quad9, which receives the names of
        the websites that your Mac opens. Deriba asks for your permission first if you or your company did not allow this behavior
        permanently.
      </p>

      <h2>Questions to a language model</h2>
      <p>
        Apple’s language model runs on your Mac. Deriba can use Claude, a service of Anthropic, and ChatGPT, a service of OpenAI, with an
        API key. These services receive the question, the previous question with its answer, the checks and measurements of the connection,
        the latest problems and repairs, and permissions to Deriba. Deriba replaces IP addresses and the names of Macs, VPNs, people and
        offices with placeholders. It cannot recognize other names. For example, the service receives the name of a customer whom you
        mention in your question.
      </p>
      <p>
        If you have added your own API key, Deriba also asks Claude or ChatGPT automatically for an explanation when it finds a problem that
        it cannot repair. If your company has added a key, our server requests such explanations for the problems in the offices of the
        company and stores them together with the problems. Our server does not store the questions that people type into the dashboard or
        the answers to them.
      </p>
      <StorageByProviders />

      <h2>Macs of a company</h2>
      <p>
        If your Mac is connected to a company, Deriba sends reports to our server. The people whom the company has invited to the dashboard
        can read them.
      </p>
      <ul>
        <li>
          All reports contain the name, model and macOS version of the Mac, the version of Deriba and the name of the user. From the time of
          the last report, your company can see whether the Mac is on.
        </li>
        <li>
          In an office, the reports also contain the times of all problems and repairs, and the packet loss and round-trip time per minute.
        </li>
        <li>
          At your home, the reports contain the days on which problems and repairs occurred. The time is included only for repairs that your
          company started. Your company can see a current problem only if Deriba offers a repair for it.
        </li>
        <li>The reports never contain the name of your Wi-Fi network, the IP address of your router or the websites that you visit.</li>
      </ul>
      <p>
        Deriba treats a location as a home until an administrator registers it as an office in the dashboard. If an administrator marks a
        Mac as a server, its reports always contain the same details as in an office. Desktop Macs that join a company while nobody is
        signed in to macOS are marked as servers automatically, and administrators can remove this mark.
      </p>
      <p>
        If your company has added an API key, our server forwards the questions that you ask on the Mac to Claude or ChatGPT. It also
        forwards the latest problems and repairs with their times, even while you are at home. In an office, the Mac also asks automatically
        for an explanation when Deriba finds a problem that it cannot repair, and our server forwards this question too. The server does not
        store this data or show it to your company.
      </p>
      <p>
        Our server does not store the hardware ID of the Mac or the public IP address of your network. Deriba converts both into codes,
        which our server uses to recognize the Mac and the other Macs in the same network.
      </p>
      <p>
        Your company can start only the repairs that Deriba offers on your Mac. If you or your company allowed tasks for Claude Code or
        Codex, administrators can also give instructions to these programs and read the results in the dashboard. Claude Code can read the
        measurements of Deriba and the files in the folder that you or your company selected, whereas Codex can read all files of your user
        account. The programs send the content that they read to their providers, Anthropic and OpenAI.
      </p>

      <h2>Storage periods on our server</h2>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">Data</th>
            <th scope="col">Period</th>
          </tr>
        </thead>
        <tbody>
          {RETENTION.map(([data, time]) => (
            <tr key={data}>
              <td>{data}</td>
              <td>{time}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Purchases</h2>
      <p>
        Our reseller <a href="https://www.paddle.com">Paddle</a> processes the payment and receives the data that you enter in its payment
        form. Paddle informs us of your e-mail address and the product that you bought. We do not receive your card number. Our website does
        not contact Paddle before you start a payment.
      </p>
      <p>
        We send the license key to your e-mail address and store the address together with the license, which allows us to send you the key
        again if you lose it. The key itself also contains the address. Deriba verifies the key on your Mac without contacting a server. If
        you want us to delete your address, <a href={`${base}support/`}>contact our support</a>.
      </p>

      <h2>Other recipients</h2>
      <ul>
        <li>The companies that host our server and deliver our e-mails process the data that is described on this page.</li>
        <li>
          If your company has connected Slack, Microsoft Teams or a ticket system, this service receives the messages about problems and
          repairs.
        </li>
        <li>If you sign in with your Google or Microsoft account, Google or Microsoft learns that you use Deriba.</li>
      </ul>

      <h2>This website</h2>
      <p>
        The public pages do not use cookies. When you sign in to the dashboard, your browser stores two cookies. One of them identifies your
        account for 30 days, and the other one prevents other websites from sending requests in your name. Your account contains your e-mail
        address and, if you sign in with Google or Microsoft, your name.
      </p>

      <h2>Access and deletion</h2>
      <p>
        If you want to delete the measurements on your own Mac, <a href={`${base}help/install/`}>remove Deriba</a>. You can delete your
        account in the settings of the dashboard, where owners can also delete the company with all its data. The last owner of a company
        has to delete the company or make another member an owner first. If you want to know which other data we store about you, or if you
        want us to delete it, <a href={`${base}support/`}>contact our support</a>.
      </p>
      <p className="secondary">Last updated: December 29, 2026</p>
    </>
  );
}
