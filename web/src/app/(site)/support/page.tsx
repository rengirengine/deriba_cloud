import type { Metadata } from "next";
import { Support } from "../Support";

export const metadata: Metadata = {
  title: "Support",
  description: "Contact the support of Deriba by e-mail, or find the solution to common problems in the help pages.",
};

export default function SupportPage() {
  return (
    <Support base="/">
      <h2>Missing sign-in code</h2>
      <p>
        Search the spam folder of your mailbox for the e-mail with the code. A code is valid for up to 10 minutes and becomes invalid when
        you request a new one. If a company invited you, enter the e-mail address to which the company sent the invitation.
      </p>
    </Support>
  );
}
