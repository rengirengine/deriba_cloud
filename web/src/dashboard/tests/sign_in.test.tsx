import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { signInAddress } from "../api";
import { aCard, anAnswer, aNow, answers, later, noteWhereTo, refused, theSettings, theTeam, twoCompanies } from "./server";

const ID = "00000000-0000-4000-8000-000000000001";
const CARD = `/cards/${ID}/answer`;
const CONFIRM = { detail: "This action requires a new sign-in with a code, which Deriba sends to your e-mail address.", sign_in: "/accounts/reauthenticate/code/" };

/** Loads the programs of a page again, as after the sign-in. */
async function load(page: "CardPage" | "NowPage" | "SettingsPage" | "TeamPage", address: string) {
  cleanup();
  vi.resetModules();
  vi.unstubAllGlobals();
  history.replaceState(null, "", address);
  const loaded = (await import(`../${page}.tsx`)) as Record<string, React.ComponentType>;
  const Page = loaded[page]!;
  return () => render(<Page />);
}

const store = (path: string, body: unknown, values: object = {}) =>
  sessionStorage.setItem("deriba.pending", JSON.stringify({ method: "POST", path, body, done: "Done.", at: Date.now(), mark: "m1", ...values }));

test("a change of the settings is repeated once after the sign-in, and the page says so", async () => {
  const levels: Record<number, "ask" | "alone"> = { 1: "ask", 2: "ask" };
  let isFresh = false;
  const reply = (path: string, sent?: Record<string, unknown>) => {
    if (path === "/api/now") return aNow({ companies: twoCompanies });
    if (sent) {
      if (!isFresh) return refused(403, CONFIRM);
      levels[sent.company_id as number] = sent.level as "alone";
      return { ok: true };
    }
    const id = Number(new URL(path, "http://localhost").searchParams.get("company_id"));
    return theSettings({ company: { id, name: `Company ${id}`, level: levels[id]!, time_zone: "UTC" } });
  };

  let show = await load("SettingsPage", "/app/settings/?company=2");
  const before = answers(reply);
  const left = noteWhereTo();
  show();
  await userEvent.click(await screen.findByLabelText(/^Restart Wi-Fi, .* automatically/));
  await userEvent.click(screen.getByRole("button", { name: "Save the setting for repairs" }));
  await waitFor(() => expect(left).toHaveBeenCalledOnce());
  const [page, next] = (left.mock.calls[0]![0] as string).split("?next=");
  expect(page).toBe("/accounts/reauthenticate/code/");
  const back = decodeURIComponent(next!);
  expect(back).toMatch(/^\/app\/settings\/\?company=2&confirmed=\w+$/);
  expect(before.changes()).toHaveLength(1);

  isFresh = true;
  show = await load("SettingsPage", back);
  const after = answers(reply);
  show();
  await screen.findByDisplayValue("Company 2", { exact: true });
  expect(screen.getByLabelText<HTMLInputElement>(/^Restart Wi-Fi, .* automatically/).checked).toBe(true);
  expect(screen.getByText("The setting for repairs was saved.").getAttribute("role")).toBe("status");
  expect(after.changes()).toEqual([["POST", "/api/settings", { company_id: 2, level: "alone" }]]);
  // A second loading of the page must not change anything.
  expect(location.search).toBe("?company=2");
  expect(sessionStorage).toHaveLength(0);
});

test("the new role is there when the person comes back", async () => {
  const show = await load("TeamPage", "/app/team/?company=1&confirmed=m1");
  let role: "viewer" | "helper" = "viewer";
  answers((path, sent) => {
    if (path === "/api/now") return aNow();
    if (sent) role = "helper";
    const [mia, tom, lena] = theTeam().people;
    return theTeam({ people: [mia!, tom!, { ...lena!, role }] });
  });
  store("/team/role", { company_id: 1, email: "lena@example.com", role: "helper" });
  show();
  expect((await screen.findByRole("row", { name: /^lena@example\.com/ })).textContent).toContain("Help desk");
  expect(screen.getByText("Done.").getAttribute("role")).toBe("status");
});

test("the page says that a rule was removed after the sign-in", async () => {
  let isFresh = false;
  const reply = (path: string) => {
    if (path === "/api/ask") return anAnswer({ rule_ids: [7] });
    return path === "/api/now" ? aNow() : isFresh ? { ok: true } : refused(403, CONFIRM);
  };
  let show = await load("NowPage", "/app/");
  answers(reply);
  const left = noteWhereTo();
  show();
  await userEvent.type(await screen.findByLabelText("Question or instruction"), "Never disconnect the VPN{Enter}");
  await userEvent.click(await screen.findByRole("button", { name: "Undo" }));
  await waitFor(() => expect(left).toHaveBeenCalledOnce());

  isFresh = true;
  show = await load("NowPage", decodeURIComponent((left.mock.calls[0]![0] as string).split("?next=")[1]!));
  const { changes } = answers(reply);
  show();
  expect((await screen.findByText("Deriba no longer follows your last instruction.")).getAttribute("role")).toBe("status");
  expect(changes()).toEqual([["POST", "/api/settings", { company_id: 1, withdraw_rules: [7] }]]);
});

test("a person who has left their only company sees the confirmation", async () => {
  const show = await load("TeamPage", "/app/team/?confirmed=m1");
  let companies = twoCompanies.slice(0, 1);
  answers((_, sent) => {
    if (sent) companies = [];
    return aNow({ companies });
  });
  store("/team/remove", { company_id: 1, email: "mia@example.com" }, { done: "You have left Example." });
  show();
  await screen.findByText(/^You do not belong to a company yet\./);
  expect(screen.getByText("You have left Example.").getAttribute("role")).toBe("status");
});

test("the page says why the repetition failed, and does not lead to the sign-in again", async () => {
  const show = await load("CardPage", `/card/${ID}?confirmed=m1`);
  const { asked } = answers((_, sent) => (sent ? refused(403, CONFIRM) : aCard()));
  const left = noteWhereTo();
  store(CARD, { reply: "yes", text: "" });
  show();
  await screen.findByRole("button", { name: "Change the DNS server on 12 Macs" });
  expect(screen.getByRole("alert").textContent).toBe("This action requires a new sign-in with a code, which Deriba sends to your e-mail address.");
  expect(left).not.toHaveBeenCalled();
  expect(asked.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
  expect(sessionStorage).toHaveLength(0);
});

test("whoever goes back without the change changes nothing, also with a fresh sign-in", async () => {
  // The last code can be only some minutes old, so the server would accept the click.
  for (const search of ["", "?confirmed=other"]) {
    const show = await load("CardPage", `/card/${ID}${search}`);
    const { changes } = answers(() => aCard());
    store(CARD, { reply: "yes", text: "" });
    show();
    await screen.findByRole("button", { name: "Change the DNS server on 12 Macs" });
    expect(changes()).toEqual([]);
    expect(sessionStorage).toHaveLength(0);
  }
});

test("a change is not repeated after a slow sign-in, and the page says so", async () => {
  const show = await load("CardPage", `/card/${ID}?confirmed=m1`);
  const { changes } = answers(() => aCard());
  store(CARD, { reply: "yes", text: "" }, { at: Date.now() - 3_600_000 });
  show();
  await screen.findByRole("button", { name: "Change the DNS server on 12 Macs" });
  expect(screen.getByRole("alert").textContent).toBe(
    "Deriba did not carry out your last action because the new sign-in took longer than 20 minutes. Repeat the action.",
  );
  expect(changes()).toEqual([]);
});

test("after the sign-in, the person goes on to the payment or leaves the dashboard", async () => {
  const payment = "https://example.com/buy/?_ptxn=txn_1";
  for (const [path, reply, next, wanted] of [
    ["/plan/checkout", { address: payment }, undefined, payment],
    ["/me", { ok: true }, "/", "/"],
  ] as const) {
    const show = await load("SettingsPage", "/app/settings/?confirmed=m1");
    const { asked } = answers(() => reply);
    const left = noteWhereTo();
    store(path, {}, { next });
    show();
    await waitFor(() => expect(left.mock.calls).toEqual([[wanted]]));
    // The page reads nothing more, because without an account it would lead to the sign-in.
    expect(asked).toHaveBeenCalledTimes(1);
  }
});

test("the page shows no old button while the repeated click has no answer", async () => {
  const show = await load("CardPage", `/card/${ID}?confirmed=m1`);
  const answer = later<unknown>();
  answers((_, sent) => (sent ? answer.promise : aCard({ state: "working", yes: null, no: null, text: "The repair is in progress on all 12 Macs." })));
  store(CARD, { reply: "yes", text: "" });
  show();
  await act(async () => undefined);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Problem");
  expect(screen.queryByRole("button")).toBeNull();
  await act(async () => answer.resolve({ ok: true }));
  expect(await screen.findByText("The repair is in progress on all 12 Macs.")).toBeTruthy();
});

test("the way to the sign-in keeps the whole address", () => {
  history.replaceState(null, "", "/app/macs/?state=on&q=anna#list");
  expect(signInAddress("/accounts/login/code/")).toBe(`/accounts/login/code/?next=${encodeURIComponent("/app/macs/?state=on&q=anna#list")}`);
});

test("a session that ended leads to the sign-in and back", async () => {
  const show = await load("CardPage", `/card/${ID}`);
  answers(() => refused(401, { detail: "Unauthorized" }));
  const left = noteWhereTo();
  show();
  await waitFor(() => expect(left).toHaveBeenCalledWith(`/accounts/login/code/?next=${encodeURIComponent(`/card/${ID}`)}`));
  expect(screen.queryByRole("alert")).toBeNull();
});
