import type { Metadata } from "next";
import { WikiList } from "@/wiki/WikiList";

export const metadata: Metadata = { title: "Help" };

export default function HelpPage() {
  return <WikiList base="/app/help/" first={["Companies"]} />;
}
