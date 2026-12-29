import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Company, Settings } from "../api";
import { SettingsPage } from "../SettingsPage";
import { aCompany, aNow, answers, expectAccessible, later, noteWhereTo, open, refused, thePlan, theSettings } from "./server";

const show = () => open(<SettingsPage />, "/app/settings/");

function withSettings(settings: Settings | (() => Settings), change: (sent: Record<string, unknown>) => unknown = () => ({ ok: true })) {
  return answers((path, sent) => {
    if (sent) return change(sent);
    return path === "/api/now" ? aNow() : typeof settings === "function" ? settings() : settings;
  });
}

test("the page has its heading before the data arrive", async () => {
  answers(() => later().promise);
  show();
  expect(screen.getByRole("heading", { level: 1, name: "Settings" })).toBeTruthy();
  expect(screen.getByText("Loading")).toBeTruthy();
  await expectAccessible();
});

test("the arrow keys go through the levels, and only the button saves", async () => {
  let level: Settings["company"]["level"] = "ask";
  const { changes } = withSettings(
    () => theSettings({ company: { ...theSettings().company, level } }),
    (sent) => {
      level = sent.level as typeof level;
      return { ok: true };
    },
  );
  show();
  const present = await screen.findByRole("radio", { name: "Ask for permission before all repairs" });
  present.focus();
  await userEvent.keyboard("{ArrowUp}");
  expect(
    screen.getByRole<HTMLInputElement>("radio", { name: /^Restart Wi-Fi, request a new IP address and clear the DNS cache automatically/ })
      .checked,
  ).toBe(true);
  expect(changes()).toEqual([]);
  await expectAccessible();
  await userEvent.click(screen.getByRole("button", { name: "Save the setting for repairs" }));
  expect(changes()).toEqual([["POST", "/api/settings", { company_id: 1, level: "alone" }]]);
  expect(await screen.findByText("Saved.")).toBeTruthy();
});

test("a rule names its author, and asks before it goes", async () => {
  const sentence = "Never disconnect the VPN on any Mac";
  let rules = [{ id: 7, sentence, by: "Mia" }];
  const { changes } = withSettings(
    () => theSettings({ rules }),
    () => {
      rules = [];
      return { ok: true };
    },
  );
  show();
  expect((await screen.findByText(/^Created by/)).textContent).toBe("Created by Mia");
  expect(screen.queryByText("Your company has not created any rules yet.")).toBeNull();
  await userEvent.click(await screen.findByRole("button", { name: `Remove the rule: ${sentence}` }));
  const dialog = within(await screen.findByRole("alertdialog", { name: "Remove this rule?" }));
  expect(dialog.getByText(/^Deriba will stop following the rule/).textContent).toContain(`“${sentence}”`);
  await expectAccessible();
  await userEvent.click(dialog.getByRole("button", { name: "Remove" }));
  expect(changes()).toEqual([["POST", "/api/settings", { company_id: 1, withdraw_rule: 7 }]]);
  await screen.findByText("Your company has not created any rules yet.");
  expect(document.activeElement).not.toBe(document.body);
});

test("a wrong address says why at its field", async () => {
  withSettings(theSettings(), () =>
    refused(422, { detail: "Enter the webhook URL from Slack, which begins with https://hooks.slack.com/." }),
  );
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Connect Slack" }));
  const field = screen.getByLabelText("Webhook URL from Slack");
  await userEvent.type(field, "https://example.com");
  await userEvent.click(screen.getByRole("button", { name: "Save Slack" }));
  await waitFor(() => expect(field.getAttribute("aria-invalid")).toBe("true"));
  const described = field.getAttribute("aria-describedby")!.split(" ").map((id) => document.getElementById(id)!.textContent);
  expect(described).toEqual([
    "Create an incoming webhook for a channel in Slack and enter its URL, which begins with https://hooks.slack.com/services/.",
    "Enter the webhook URL from Slack, which begins with https://hooks.slack.com/.",
  ]);
  expect((field as HTMLInputElement).value).toBe("https://example.com");
  await expectAccessible();
});

test("a saved key never appears, and its removal asks first", async () => {
  let hasKey = true;
  const { changes } = withSettings(
    () => theSettings({ llm: { service: hasKey ? "chatgpt" : "", monthly_limit_dollars: 50, used_dollars: 3.2 } }),
    () => {
      hasKey = false;
      return { ok: true };
    },
  );
  show();
  await screen.findByText(
    "ChatGPT answers questions about your Macs and explains problems that Deriba cannot repair. Your company has used $3.20 of its monthly limit of $50.00.",
  );
  // Only the service that has the key receives the data.
  expect(screen.getByText(/receives the question, the rules, the current problems/).textContent).toMatch(/^OpenAI receives/);
  expect(screen.getByText(/^The limit also applies/).textContent).toContain(
    "Deriba informs the owners by e-mail and does not use ChatGPT until the next month begins",
  );
  expect(screen.getByText("Saved for ChatGPT")).toBeTruthy();
  expect(screen.queryByLabelText(/^API key from/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Delete API key" }));
  const dialog = within(await screen.findByRole("alertdialog", { name: "Delete API key?" }));
  expect(dialog.getByText(/^Without the key, ChatGPT can no longer answer questions about your Macs/)).toBeTruthy();
  expect(changes()).toEqual([]);
  await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
  expect(changes()).toEqual([["POST", "/api/settings", { company_id: 1, llm_key: "" }]]);
  await screen.findByText(/To use one of them, add an API key from Anthropic or OpenAI/);
  expect(screen.getByText(/^Anthropic or OpenAI receives the question/)).toBeTruthy();
});

test("one field accepts the key of both services", async () => {
  let service: "" | "chatgpt" = "";
  const { changes } = withSettings(
    () => theSettings({ llm: { service, monthly_limit_dollars: 50, used_dollars: 0 } }),
    () => {
      service = "chatgpt";
      return { ok: true };
    },
  );
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Add API key" }));
  await userEvent.type(screen.getByLabelText(/^API key from Anthropic or OpenAI/), "sk-proj-invented");
  await expectAccessible();
  await userEvent.click(screen.getByRole("button", { name: "Save API key" }));
  await screen.findByText("Saved for ChatGPT");
  expect(changes()).toEqual([["POST", "/api/settings", { company_id: 1, llm_key: "sk-proj-invented" }]]);
});

test("two quick presses of Enter save once", async () => {
  const saved = later<unknown>();
  const { changes } = withSettings(theSettings(), () => saved.promise);
  show();
  const name = await screen.findByLabelText("Name");
  await userEvent.clear(name);
  await userEvent.type(name, "Muster{Enter}{Enter}");
  expect(changes()).toEqual([["POST", "/api/settings", { company_id: 1, name: "Muster" }]]);
  await act(async () => saved.resolve({ ok: true }));
});

test("a new link needs a second click, and the old one does not stay", async () => {
  let link = "https://example.com/join/OLD";
  const { changes } = withSettings(
    () => theSettings({ join: { link, command: `sudo deriba connect ${link}` } }),
    () => {
      link = "https://example.com/join/NEW";
      return { ok: true };
    },
  );
  show();
  await screen.findByText(link);
  await userEvent.click(screen.getByRole("button", { name: "Replace link" }));
  await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Replace link" }));
  await screen.findByText("https://example.com/join/NEW");
  const said = await screen.findByText(/^The link was replaced\. Copy the new link/);
  expect(said.getAttribute("role")).toBe("status");
  expect(document.body.textContent).not.toContain("OLD");
  expect(changes()).toEqual([["POST", "/api/settings", { company_id: 1, replace_code: true }]]);
});

test("an administrator sees who can add an API key, and no fields that the server would refuse", async () => {
  answers((path) =>
    path === "/api/now" ? aNow({ companies: [aCompany({ may: ["rules", "macs", "messages"] })] }) : theSettings({ llm: null, plan: null }),
  );
  show();
  expect((await screen.findByRole("link", { name: "View the owners" })).getAttribute("href")).toBe("/app/team/?company=1");
  expect(screen.queryByRole("heading", { name: "Company" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "Seats" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Add API key" })).toBeNull();
  await expectAccessible();
});

test("a viewer learns who can change the settings, and sees no error", async () => {
  const { asked } = answers(() => aNow({ companies: [aCompany({ may: [] })] }));
  show();
  expect(await screen.findByText(/^Only administrators and owners can view and change the settings of Example\./)).toBeTruthy();
  expect(screen.getByRole("link", { name: "View the administrators" }).getAttribute("href")).toBe("/app/team/?company=1");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(asked.mock.calls.map(([path]) => path)).toEqual(["/api/now"]);
  expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  await expectAccessible();
});

/** The channels of the company do not apply to these messages. */
const COSTS = "Owners receive messages about costs immediately and always by e-mail.";

const UNCONFIRMED = /^Somebody still has to open the link that Deriba sent to help@example\.com and confirm the address\./;

test("the address for tickets waits for somebody there", async () => {
  withSettings(theSettings({ messages: { slack: true, teams: false, ticket_email: "", asked_ticket_email: "help@example.com" } }));
  show();
  expect(await screen.findByText(UNCONFIRMED)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Disconnect Slack" })).toBeTruthy();
  expect(screen.getByText(/^Deriba sends the notifications only to/).textContent).toBe(
    `Deriba sends the notifications only to the services that you have connected. ${COSTS}`,
  );
  await userEvent.click(screen.getByRole("button", { name: "Disconnect Slack" }));
  expect((await screen.findByRole("alertdialog", { name: "Disconnect Slack?" })).textContent).toContain(
    "Deriba will delete the webhook URL and stop sending notifications to Slack. If no other service is connected, all members will receive the notifications by e-mail.",
  );
});

test("an unanswered question to the ticket system can be canceled", async () => {
  let asked_ticket_email = "help@example.com";
  const { changes } = withSettings(
    () => theSettings({ messages: { slack: false, teams: false, ticket_email: "old@example.com", asked_ticket_email } }),
    () => {
      asked_ticket_email = "";
      return { ok: true };
    },
  );
  show();
  expect(await screen.findByText(UNCONFIRMED)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Cancel the request" }));
  // The confirmed address stays connected.
  expect(changes()).toEqual([["POST", "/api/settings", { company_id: 1, ticket_email: "old@example.com" }]]);
  await waitFor(() => expect(screen.queryByText(UNCONFIRMED)).toBeNull());
});

test("the page mentions the e-mails to all members until a service is connected", async () => {
  withSettings(theSettings());
  show();
  expect((await screen.findByText(/^All members receive the notifications by e-mail until you connect/)).textContent).toContain(COSTS);
  expect(screen.getByText(/^Deriba notifies you if an office is offline for 3 minutes/).textContent).toContain(
    "Another notification follows when the office is online again or when somebody has approved or postponed the repair.",
  );
});

test("the options for agents follow the changes of other administrators", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let agents: Partial<Settings> = { agent_tasks: "never", agent_folder: "" };
  withSettings(() => theSettings(agents));
  show();
  expect((await screen.findByRole<HTMLInputElement>("radio", { name: "Prohibit tasks" })).checked).toBe(true);
  agents = { agent_tasks: "change", agent_folder: "~/Projects" };
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(screen.getByRole<HTMLInputElement>("radio", { name: /^Also allow changes to files/ }).checked).toBe(true);
  expect(screen.getByLabelText<HTMLInputElement>("Folder").value).toBe("~/Projects");
});

test("the choice for the agents goes into the profile, and an old profile keeps the old choice", async () => {
  let agents: Partial<Settings> = { agent_tasks: "never", agent_folder: "" };
  const { changes } = withSettings(
    () => theSettings(agents),
    ({ agent_tasks, agent_folder }) => {
      agents = { agent_tasks, agent_folder } as Partial<Settings>;
      return { ok: true };
    },
  );
  show();
  const choice = within(await screen.findByRole("group", { name: /^Tasks for Claude Code and Codex/ }));
  expect(choice.getByRole<HTMLInputElement>("radio", { name: "Prohibit tasks" }).checked).toBe(true);
  expect(screen.queryByLabelText("Folder")).toBeNull();
  await userEvent.click(choice.getByRole("radio", { name: /^Also allow changes to files/ }));
  await expectAccessible();
  const save = screen.getByRole("button", { name: "Save the setting for tasks" });
  // Changes stay inside the folder, so they need one.
  await userEvent.click(save);
  expect(changes()).toEqual([]);
  await userEvent.type(screen.getByLabelText("Folder"), "~/Projects");
  await userEvent.click(save);
  expect(changes()).toEqual([["POST", "/api/settings", { company_id: 1, agent_tasks: "change", agent_folder: "~/Projects" }]]);
  expect(await screen.findByText(/^The setting was saved\. Download the new profile and upload it to your device management/)).toBeTruthy();
  // Without tasks, the profile contains no folder.
  await userEvent.click(choice.getByRole("radio", { name: "Prohibit tasks" }));
  await userEvent.click(save);
  expect(changes().at(-1)).toEqual(["POST", "/api/settings", { company_id: 1, agent_tasks: "never", agent_folder: "" }]);
});

test("a company goes only after somebody has typed its name", async () => {
  let companies: Company[] = [aCompany(), aCompany({ id: 2, name: "Muster" })];
  const { changes } = answers((path, sent) => {
    if (sent) companies = companies.slice(0, 1);
    if (path === "/api/now") return aNow({ companies });
    const { id, name } = companies.find((company) => path.endsWith(`=${company.id}`)) ?? companies[0]!;
    return sent ? { ok: true } : theSettings({ company: { ...theSettings().company, id, name } });
  });
  open(<SettingsPage />, "/app/settings/?company=2");
  await userEvent.click(await screen.findByRole("button", { name: "Delete company" }));
  const dialog = within(await screen.findByRole("alertdialog", { name: "Delete Muster?" }));
  expect(document.activeElement).toBe(dialog.getByRole("button", { name: "Cancel" }));
  await userEvent.type(dialog.getByLabelText("Enter Muster to confirm the deletion"), "Must{Enter}");
  expect(changes()).toEqual([]);
  await expectAccessible();
  await userEvent.type(dialog.getByLabelText("Enter Muster to confirm the deletion"), "er{Enter}");
  expect(changes()).toEqual([["POST", "/api/company/delete", { company_id: 2, name: "Muster" }]]);
  expect((await screen.findByText("The company Muster was deleted.")).getAttribute("role")).toBe("status");
  expect(await screen.findByRole("heading", { name: "Add Macs" })).toBeTruthy();
  expect(location.search).toBe("");
});

test("a company that pays has to cancel its seats before anybody can delete it", async () => {
  withSettings(theSettings({ plan: thePlan({ state: "active" }) }));
  show();
  expect(await screen.findByText(/^Before you can delete the company, you have to cancel its seats/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Delete company" })).toBeNull();
});

test.each([
  ["a viewer", [aCompany({ may: [] })]],
  ["a person without a company", []],
])("%s can delete the own account", async (_, companies) => {
  let isLast = true;
  const refusal = "You are the last owner of Example. Make another member an owner, or delete the company before you delete your account.";
  const { changes } = answers((path, _sent, method) => {
    if (method === "DELETE") return isLast ? refused(409, { detail: refusal }) : { ok: true };
    return path === "/api/now"
      ? aNow({ companies })
      : refused(403, { detail: "Only administrators and owners can change the rules of the company." });
  });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Delete account" }));
  const dialog = within(await screen.findByRole("alertdialog", { name: "Delete your account?" }));
  await expectAccessible();
  expect(changes()).toEqual([]);
  await userEvent.click(dialog.getByRole("button", { name: "Delete account" }));
  expect((await dialog.findByRole("alert")).textContent).toBe(refusal);
  isLast = false;
  const left = noteWhereTo();
  await userEvent.click(dialog.getByRole("button", { name: "Delete account" }));
  await waitFor(() => expect(left.mock.calls).toEqual([["/"]]));
  expect(changes().map(([method, path]) => [method, path])).toEqual(Array(2).fill(["DELETE", "/api/me"]));
});
