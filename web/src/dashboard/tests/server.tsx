import { render } from "@testing-library/react";
import axe from "axe-core";
import type { ReactNode } from "react";
import DashboardLayout from "@/app/(dashboard)/layout";
import type { Answer, Card, Company, Now, OneMac, Permission, Plan, PlanInSettings, Settings, Task, Team } from "../api";

/** Renders a page with the layout of the dashboard at this address. */
export function open(page: ReactNode, address: string) {
  history.replaceState(null, "", address);
  return render(<DashboardLayout>{page}</DashboardLayout>);
}

type Reply = (path: string, sent: Record<string, unknown> | undefined, method: string) => unknown;

/** Answers all requests of the page. The reply can be a document or a Response. */
export function answers(reply: Reply) {
  const asked = vi.fn(async (path: string, options?: RequestInit) => {
    const document = await reply(path, options?.body ? JSON.parse(options.body as string) : undefined, options?.method ?? "GET");
    return document instanceof Response ? document : new Response(JSON.stringify(document));
  });
  vi.stubGlobal("fetch", asked);
  /** The requests that change something. */
  const changes = () =>
    asked.mock.calls
      .filter(([, options]) => options?.method !== "GET")
      .map(([path, options]) => [options?.method, path, options?.body && JSON.parse(options.body as string)]);
  return { asked, changes };
}

export const refused = (status: number, document: unknown) => new Response(JSON.stringify(document), { status });

/** An answer whose time the test determines. */
export function later<Value>() {
  let resolve!: (value: Value) => void;
  const promise = new Promise<Value>((done) => (resolve = done));
  return { promise, resolve };
}

/** Records the address of a navigation, because jsdom does not support navigation. */
export function noteWhereTo() {
  const assign = vi.fn();
  const { href, pathname, search, hash } = location;
  vi.stubGlobal("location", { href, pathname, search, hash, assign });
  return assign;
}

/** Runs axe. jsdom does not render colors, so look.test.ts checks the contrasts. */
export async function expectAccessible() {
  const { violations } = await axe.run(document, { rules: { "color-contrast": { enabled: false } } });
  expect(violations.map(({ id, nodes }) => [id, ...nodes.map((node) => node.html)])).toEqual([]);
}

const EVERYTHING: Permission[] = ["repair", "ask", "rules", "macs", "messages", "tasks", "invite", "roles", "llm", "company"];

const aPlan: Plan = { macs_used: 84, seats: 100, notice: null };

export const aCompany = (values: Partial<Company> = {}): Company => ({
  id: 1, name: "Example", zone: "Europe/Berlin", may: EVERYTHING, plan: aPlan, ...values,
});

export const thePlan = (values: Partial<PlanInSettings> = {}): PlanInSettings => ({
  ...aPlan, state: "alpha", trial_ends: null, renews: null, ends: null, has_invoices: false, alpha_ends: null, ...values,
});

export const twoCompanies = [aCompany(), aCompany({ id: 2, name: "Muster" })];

export const aCard = (values: Partial<Card> = {}): Card => ({
  id: "c1", kind: "problem", state: "open", headline: "Berlin: 12 of 84 Macs cannot reach websites.", text: "The DNS server of this network is not responding.",
  yes: "Change the DNS server on 12 Macs", no: "Not now", undo: null, risk: null, ask_whom: null, asks_name: false, copy: null, why: ["The DNS server of the network is not responding, but the DNS server of Cloudflare (1.1.1.1) or Quad9 (9.9.9.9) responds."],
  mac_ids: [1, 2], answered_by: null, ...values,
});

export const aResult = (values: Partial<Card> = {}) =>
  aCard({ state: "done", yes: null, no: null, undo: "Undo", text: "The internet connection is working again on all 12 Macs.", ...values });

export const aNow = (values: Partial<Now> = {}): Now => ({
  companies: [aCompany()], invitations: [], headline: "Deriba did not detect any problems.", note: "72 of 84 Macs are online.", cards: [], later: [], repaired: [], mac_count: 84, offices: [], macs_without_card: [], ...values,
});

export const anAnswer = (values: Partial<Answer> = {}): Answer => ({ text: "Understood.", copy: "", choices: [], card: null, rule_ids: [], company_id: 1, ...values });

export const theSettings = (values: Partial<Settings> = {}): Settings => ({
  company: { id: 1, name: "Example", level: "ask", time_zone: "Europe/Berlin" }, rules: [],
  messages: { slack: false, teams: false, ticket_email: "", asked_ticket_email: "" },
  join: { link: "https://example.com/join/A", command: "sudo deriba connect https://example.com/join/A" }, has_package: true,
  llm: { service: "", monthly_limit_dollars: 50, used_dollars: 0 }, plan: thePlan(), agent_tasks: "never", agent_folder: "", ...values,
});

export const aMac = (values: Partial<OneMac> = {}): OneMac => ({
  id: 5, name: "Toms-MacBook", person: "Tom Fischer", company: "Example", place: "Berlin", state: "Connection is working", is_on: true, has_problem: false,
  model: "Mac15,12", os_version: "26.2", deriba_version: "1.0", is_server: false, is_portable: true, last_contact_at: new Date().toISOString(),
  zone: "Europe/Berlin", may: EVERYTHING, is_private: false, is_outside_plan: false, lines: [], log: [], card: null, fix: null, fix_risk: null, agents: null, tasks: [], ...values,
});

export const aTask = (values: Partial<Task> = {}): Task => ({
  id: "t1", agent_name: "Claude Code", level: "look", text: "Why does the build fail?", state: "done", state_text: "Claude Code has finished the task.",
  answer: "A version does not exist.", proposal: "", can_approve: false, can_stop: false, asked_by: "Mia", asked_at: "2026-12-27T09:00:00Z",
  ...values,
});

export const theTeam = (values: Partial<Team> = {}): Team => ({
  company: { id: 1, name: "Example" }, you: { role: "owner" },
  people: [
    { email: "mia@example.com", name: "Mia Berg", role: "owner", is_you: true },
    { email: "tom@example.com", name: "Tom Fischer", role: "admin", is_you: false },
    { email: "lena@example.com", name: "", role: "viewer", is_you: false },
  ],
  invited: [{ email: "omar@example.com", role: "helper" }],
  roles: [
    { role: "viewer", name: "Viewer", summary: "Viewers can view all pages except the settings of the company." },
    { role: "helper", name: "Help desk", summary: "The help desk can also ask questions, start repairs and undo repairs." },
    { role: "admin", name: "Administrator", summary: "Administrators can also add and remove Macs." },
    { role: "owner", name: "Owner", summary: "Owners can also manage the administrators, the other owners, the API key, the seats and the company itself." },
  ],
  may_give: ["viewer", "helper", "admin", "owner"],
  activity: [{ at: "2026-12-26T09:00:00Z", person: "tom@example.com", text: "Paused automatic repairs and notifications in Berlin until Monday, 07:00." }], ...values,
});
