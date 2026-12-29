import type { Metadata } from "next";
import { Privacy } from "../Privacy";

export const metadata: Metadata = {
  title: "Privacy",
  description:
    "Deriba measures your internet connection. It does not record your visited websites. We do not use your data for advertising or analytics.",
};

export default function PrivacyPage() {
  return <Privacy base="/" />;
}
