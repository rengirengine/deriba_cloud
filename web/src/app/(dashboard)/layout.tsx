import type { ReactNode } from "react";
import { Header } from "@/dashboard/Header";
import { Main } from "@/dashboard/Main";
import "@/dashboard/dashboard.css";

/** The pages for people who are signed in. Their links stay below /app/, because the pages of the website have another header. */
export default function DashboardLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <a className="skip" href="#content">
        Skip to content
      </a>
      <Header />
      <Main>{children}</Main>
      <footer className="footer">
        <a href="/app/support/">Support</a>
        <a href="/app/pricing/">Prices</a>
        <a href="/app/privacy/">Privacy</a>
      </footer>
    </>
  );
}
