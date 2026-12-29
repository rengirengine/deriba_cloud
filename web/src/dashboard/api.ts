/** The requests to server/fleet/api.py and the types of their answers. */

export type Role = "viewer" | "helper" | "admin" | "owner";

export type Permission = "repair" | "ask" | "rules" | "macs" | "messages" | "tasks" | "invite" | "roles" | "llm" | "company";

export interface Company {
  id: number;
  name: string;
  /** The IANA time zone for all times of this company. */
  zone: string;
  may: Permission[];
  plan: Plan;
}

export interface Plan {
  macs_used: number;
  /** Null during the alpha and the trial, which do not limit the number of Macs. */
  seats: number | null;
  /** Set if this person has to decide something about the seats. */
  notice: string | null;
}

export interface PlanInSettings extends Plan {
  state: "alpha" | "trial" | "none" | "active" | "past_due" | "ended";
  trial_ends: string | null;
  /** The date of the next payment. */
  renews: string | null;
  /** The last day of canceled seats. */
  ends: string | null;
  /** True after the first payment, also if the seats were canceled during the trial. */
  has_invoices: boolean;
  /** Set as soon as the end of the alpha is announced. */
  alpha_ends: string | null;
}

export interface Card {
  id: string;
  kind: "problem" | "offline" | "silent" | "name_place" | "alone" | "new_macs";
  state: "open" | "working" | "done" | "not_done" | "undone" | "declined";
  headline: string;
  text: string;
  yes: string | null;
  no: string | null;
  undo: string | null;
  /** The side effects of the repair if the card offers it again. The text of an open card contains them. */
  risk: string | null;
  /** Names the people who can answer this card, if this person cannot. */
  ask_whom: string | null;
  asks_name: boolean;
  copy: { label: string; text: string } | null;
  why: string[];
  tip?: string | null;
  mac_ids: number[];
  answered_by: string | null;
}

/** An office with a name. */
export interface Office {
  id: number;
  name: string;
  macs: number;
  online: number;
  problems: number;
  is_offline: boolean;
}

export interface Now {
  companies: Company[];
  /** Invitations that the person has not answered yet. */
  invitations: { id: number; company: string; inviter: string }[];
  headline: string;
  note: string;
  cards: Card[];
  /** The declined and undone cards whose problem still exists. */
  later: Card[];
  /** Repairs outside offices contain the day without the time. */
  repaired: { company_id: number; at: string | null; day: string; text: string }[];
  mac_count: number;
  offices: Office[];
  /** The Macs with a problem that is not on a card. */
  macs_without_card: number[];
}

export interface Answer {
  text: string;
  copy: string;
  /** Choices without a Mac are instructions that the language model suggests. */
  choices: { label: string; mac_id: number | null; text: string }[];
  card: Card | null;
  /** The rules that this answer created. */
  rule_ids: number[];
  company_id: number;
}

export interface Mac {
  id: number;
  name: string;
  person: string;
  company: string;
  place: string;
  state: string;
  is_on: boolean;
  has_problem: boolean;
  model: string;
  os_version: string;
  deriba_version: string;
  is_server: boolean;
  is_portable: boolean;
  last_contact_at: string;
}

export interface Line {
  target: string;
  /** Seconds since 1970. */
  at: number[];
  lost: number[];
  milliseconds: (number | null)[];
}

export interface Task {
  id: string;
  agent_name: string;
  level: Level;
  /** The texts are empty for people who cannot give tasks. */
  text: string;
  state: "waiting" | "running" | "done" | "failed" | "refused" | "stopped" | "expired";
  state_text: string;
  answer: string;
  /** The change that the agent suggests. It needs an approval. */
  proposal: string;
  can_approve: boolean;
  can_stop: boolean;
  asked_by: string;
  asked_at: string;
}

export type Agent = "claude" | "codex";
type Level = "look" | "change";

export interface OneMac extends Mac {
  zone: string;
  may: Permission[];
  is_private: boolean;
  /** If true, the document does not contain measurements, cards or tasks. */
  is_outside_plan: boolean;
  lines: Line[];
  log: { at: string | null; day: string; until: string | null; text: string }[];
  /** The latest card with this Mac, including a repair that has just ended. */
  card: Card | null;
  /** The button for a repair without an open card, for example after "Not now" or during a pause. */
  fix: string | null;
  /** The side effects of this repair. */
  fix_risk: string | null;
  /** The agents that accept tasks on this Mac, or null if tasks are not allowed. */
  agents: { names: Agent[]; level: Level; is_ready: boolean } | null;
  tasks: Task[];
}

export interface Team {
  company: { id: number; name: string };
  you: { role: Role };
  people: { email: string; name: string; role: Role; is_you: boolean }[];
  invited: { email: string; role: Role }[];
  /** From the lowest role to the highest. Each role includes the permissions of the ones before it. */
  roles: { role: Role; name: string; summary: string }[];
  /** The roles that this person can assign and remove. */
  may_give: Role[];
  activity: { at: string; person: string; text: string }[];
}

export interface Settings {
  company: { id: number; name: string; level: "advise" | "ask" | "alone"; time_zone: string };
  rules: { id: number; sentence: string; by: string }[];
  /** The address in asked_ticket_email is not confirmed yet. */
  messages: { slack: boolean; teams: boolean; ticket_email: string; asked_ticket_email: string };
  join: { link: string; command: string };
  /** False until the package for device management is released. */
  has_package: boolean;
  /** Null for people who cannot manage the API key. Without a key, the service is an empty text. */
  llm: { service: "" | "claude" | "chatgpt"; monthly_limit_dollars: number; used_dollars: number } | null;
  /** Null for people who cannot manage the seats. */
  plan: PlanInSettings | null;
  /** The permissions of Claude Code and Codex in the configuration profile. */
  agent_tasks: "never" | Level;
  /** Empty if the agents can read only the measurements of Deriba. */
  agent_folder: string;
}

const PENDING = "deriba.pending";
/** Codes are valid for 10 minutes, and people may need some time before they request one. */
const PENDING_MINUTES = 20;

/** A request that needs a new sign-in. The page sends it again afterwards. */
interface Pending {
  method: string;
  path: string;
  body: unknown;
  /** The confirmation after the request has succeeded. */
  done: string;
  next?: string;
  at: number;
  /** The address contains this value only after a completed sign-in, and not after "Go back without the change". */
  mark: string;
}

interface Options {
  done?: string;
  /** The next page, if the current one is no longer useful after the request. */
  next?: string;
  signal?: AbortSignal;
}

export class Refused extends Error {
  constructor(
    text: string,
    /** Zero, if no answer came. */
    readonly status = 0,
  ) {
    super(text);
  }
}

/** The address of a sign-in page that leads back to the current page. */
export function signInAddress(page: string, mark = ""): string {
  const back = new URL(location.href);
  if (mark) back.searchParams.set("confirmed", mark);
  return `${page}?next=${encodeURIComponent(back.pathname + back.search + back.hash)}`;
}

export const cookie = (name: string) => new RegExp(`(?:^|; )${name}=([^;]*)`).exec(document.cookie)?.[1] ?? "";

async function send<Result>(method: string, path: string, body?: unknown, { done = "", next, signal }: Options = {}, isRepeated = false): Promise<Result> {
  const what = method === "GET" ? "load the latest data" : "complete this action";
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: { "Content-Type": "application/json", "X-CSRFToken": cookie("csrftoken") },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch {
    throw new Refused(signal?.aborted ? "" : `Deriba could not ${what} because the server is not responding. Check your internet connection and try again.`);
  }
  if (response.ok) return response.json() as Promise<Result>;
  const problem = (await response.json().catch(() => ({}))) as { detail?: unknown; sign_in?: string };
  if (response.status === 401) {
    location.assign(signInAddress("/accounts/login/code/"));
    return new Promise(() => undefined);
  }
  // People can return without signing in again. Do not send them back to the sign-in page.
  if (problem.sign_in && !isRepeated) {
    const mark = Math.random().toString(36).slice(2);
    const pending: Pending = { method, path, body, done, next, at: Date.now(), mark };
    sessionStorage.setItem(PENDING, JSON.stringify(pending));
    location.assign(signInAddress(problem.sign_in, mark));
    return new Promise(() => undefined);
  }
  throw new Refused(
    typeof problem.detail === "string"
      ? problem.detail
      : response.status === 422
        ? "Deriba cannot save this value because it is too long, too large or in the wrong format. Correct the value and try again."
        : `Deriba could not ${what} because the server reported an error. Try again in a minute.`,
    response.status,
  );
}

/** Waits for a repeated request first, so that the document contains its changes. */
export async function get<Result>(path: string): Promise<Result> {
  await repeated();
  return send<Result>("GET", path);
}
export const post = <Result>(path: string, body: unknown = {}, options?: Options) => send<Result>("POST", path, body, options);
export const patch = <Result>(path: string, body: unknown) => send<Result>("PATCH", path, body);
export const remove = <Result>(path: string, options?: Options) => send<Result>("DELETE", path, undefined, options);

/** Opens the page of Paddle whose address the server returns. */
export async function goTo(path: string, body: unknown) {
  const { address } = await post<{ address: string }>(path, body);
  location.assign(address);
}

/** The result of a request, or the reason why it failed. */
export interface Outcome {
  text: string;
  isProblem: boolean;
}

let repetition: Promise<Outcome> | undefined;

/** Sends the request again that needed a new sign-in. This happens once, before the page reads its first document. */
export const repeated = () => (repetition ??= repeatPending());

async function repeatPending(): Promise<Outcome> {
  const address = new URL(location.href);
  const mark = address.searchParams.get("confirmed");
  if (mark) {
    address.searchParams.delete("confirmed");
    history.replaceState(null, "", address);
  }
  const stored = sessionStorage.getItem(PENDING);
  sessionStorage.removeItem(PENDING);
  const pending = stored && (JSON.parse(stored) as Pending);
  if (!pending || pending.mark !== mark) return { text: "", isProblem: false };
  if (Date.now() - pending.at > PENDING_MINUTES * 60_000)
    return {
      text: `Deriba did not carry out your last action because the new sign-in took longer than ${PENDING_MINUTES} minutes. Repeat the action.`,
      isProblem: true,
    };
  try {
    const { address } = await send<{ address?: string }>(pending.method, pending.path, pending.body, {}, true);
    const next = address ?? pending.next;
    if (next) {
      location.assign(next);
      return await new Promise(() => undefined);
    }
    return { text: pending.done, isProblem: false };
  } catch (refused) {
    return { text: (refused as Error).message, isProblem: true };
  }
}
