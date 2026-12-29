import type { Metadata } from "next";
import { WikiList } from "@/wiki/WikiList";

export const metadata: Metadata = {
  title: "Help",
  description: "Instructions for repairing the internet connection of your Mac, finding the cause of a problem, and managing the Macs of a company.",
};

export default function HelpPage() {
  return <WikiList base="/help/" />;
}
