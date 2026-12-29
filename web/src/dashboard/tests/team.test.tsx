import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Role, Team } from "../api";
import { TeamPage } from "../TeamPage";
import { aNow, answers, expectAccessible, later, open, refused, theTeam, twoCompanies } from "./server";

const show = (address = "/app/team/") => open(<TeamPage />, address);
const you = (role: Role, may_give: Role[]): Partial<Team> => ({ you: { role }, may_give });
const rowOf = (person: string) => screen.getByRole("row", { name: new RegExp(`^${person}`) });
const buttonsOf = (person: string) => within(rowOf(person)).queryAllByRole("button");

function withTeam(team: Team | (() => Team), change: () => unknown = () => ({ ok: true })) {
  return answers((path, sent) => {
    if (sent) return change();
    return path === "/api/now" ? aNow() : typeof team === "function" ? team() : team;
  });
}

test("the page has its heading before the data arrive, and says what to do without them", async () => {
  answers(() => later().promise);
  const { unmount } = show();
  expect(screen.getByRole("heading", { level: 1, name: "Team" })).toBeTruthy();
  expect(screen.getByText("Loading")).toBeTruthy();
  await expectAccessible();
  unmount();
  answers(() => refused(500, {}));
  show();
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Deriba could not load the latest data because the server reported an error. Try again in a minute.",
  );
  expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
});

test("the table contains all members, and the page explains the roles", async () => {
  withTeam(theTeam());
  show();
  expect((await screen.findByText(/^Your role in Example is/)).textContent).toBe(
    "Your role in Example is Owner. As the only owner, you have to make another person an owner before you can leave.",
  );
  const roles = screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent);
  expect(roles).toEqual(["Roles", "Activity"]);
  // The highest role comes first, because each one includes the roles below it.
  expect(screen.getAllByRole("term").map((term) => term.textContent)).toEqual(["Owner", "Administrator", "Help desk", "Viewer"]);
  for (const { summary } of theTeam().roles) expect(screen.getByText(summary)).toBeTruthy();
  expect(within(screen.getByRole("table", { name: "Members" })).getAllByRole("rowheader").map((cell) => cell.firstChild!.textContent)).toEqual([
    "Mia Berg", "Tom Fischer", "omar@example.com", "lena@example.com",
  ]);
  expect(rowOf("Tom Fischer").textContent).toContain("Administrator");
  expect(rowOf("omar@example.com").textContent).toContain("Help desk, invited");
  // The name of a person says more than the address.
  expect(screen.getByText("Tom Fischer: Paused automatic repairs and notifications in Berlin until Monday, 07:00.")).toBeTruthy();
  expect(screen.getByText("Deriba displays the latest 50 entries to all members and deletes entries after one year.")).toBeTruthy();
  await expectAccessible();
});

test("an invitation needs an address and a role, and one button sends it", async () => {
  let isInvited = false;
  const { changes } = withTeam(
    () => theTeam({ invited: isInvited ? [{ email: "nora@example.com", role: "admin" }] : [] }),
    () => {
      isInvited = true;
      return { ok: true };
    },
  );
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Invite a person" }));
  const dialog = within(await screen.findByRole("dialog", { name: "Invite a person to Example" }));
  expect(document.activeElement).toBe(dialog.getByLabelText("E-mail address"));
  expect(document.getElementById(document.activeElement!.getAttribute("aria-describedby")!)!.textContent).toBe(
    "Deriba sends an invitation to this address. The person can join after signing in with the same address.",
  );
  expect(dialog.getAllByRole("radio").every((radio) => !(radio as HTMLInputElement).checked)).toBe(true);
  await expectAccessible();
  await userEvent.type(dialog.getByLabelText("E-mail address"), "nora@example.com");
  // Without a role, the browser asks for one.
  await userEvent.click(dialog.getByRole("button", { name: "Send invitation" }));
  expect(changes()).toEqual([]);
  await userEvent.click(dialog.getByRole("radio", { name: /^Administrator/ }));
  await userEvent.dblClick(dialog.getByRole("button", { name: "Send invitation" }));
  expect(changes()).toEqual([["POST", "/api/team/invite", { company_id: 1, email: "nora@example.com", role: "admin" }]]);
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(screen.getByText("Deriba sent an invitation to nora@example.com.").getAttribute("role")).toBe("status");
  expect(rowOf("nora@example.com").textContent).toContain("Administrator, invited");
});

test("a change of a role is one choice and one button", async () => {
  let role: Role = "viewer";
  const { changes } = withTeam(
    () => theTeam({ people: theTeam().people.map((person) => (person.name ? person : { ...person, role })) }),
    () => {
      role = "helper";
      return { ok: true };
    },
  );
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Change role of lena@example.com" }));
  const dialog = within(await screen.findByRole("dialog", { name: "Role of lena@example.com" }));
  expect(dialog.getByRole<HTMLInputElement>("radio", { name: /^Viewer/ }).checked).toBe(true);
  await expectAccessible();
  await userEvent.click(dialog.getByRole("button", { name: "Save" }));
  await userEvent.click(dialog.getByRole("radio", { name: /^Help desk/ }));
  expect(changes()).toEqual([]);
  await userEvent.click(dialog.getByRole("button", { name: "Save" }));
  expect(changes()).toEqual([["POST", "/api/team/role", { company_id: 1, email: "lena@example.com", role: "helper" }]]);
  await screen.findByText("lena@example.com now has the role Help desk.");
  expect(rowOf("lena@example.com").textContent).toContain("Help desk");
  expect(document.activeElement).not.toBe(document.body);
});

test("a refused change says why, and the dialog stays", async () => {
  withTeam(theTeam(), () =>
    refused(409, { detail: "tom@example.com is not a member of your company and does not have an open invitation." }),
  );
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Change role of Tom Fischer" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.click(dialog.getByRole("radio", { name: /^Viewer/ }));
  await userEvent.click(dialog.getByRole("button", { name: "Save" }));
  expect((await dialog.findByRole("alert")).textContent).toBe(
    "tom@example.com is not a member of your company and does not have an open invitation.",
  );
  await expectAccessible();
});

test("a removal asks first, and Escape changes nothing", async () => {
  const { changes } = withTeam(theTeam());
  show();
  const button = await screen.findByRole("button", { name: "Remove Tom Fischer" });
  button.focus();
  await userEvent.keyboard("{Enter}");
  const dialog = await screen.findByRole("alertdialog", { name: "Remove Tom Fischer from Example?" });
  expect(document.getElementById(dialog.getAttribute("aria-describedby")!)!.textContent).toContain(
    "will immediately lose access to Example",
  );
  // A held Enter must not remove anybody.
  expect(document.activeElement).toBe(within(dialog).getByRole("button", { name: "Cancel" }));
  await expectAccessible();
  await userEvent.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  await waitFor(() => expect(document.activeElement).toBe(button));
  expect(changes()).toEqual([]);

  await userEvent.click(button);
  await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove" }));
  expect(changes()).toEqual([["POST", "/api/team/remove", { company_id: 1, email: "tom@example.com" }]]);
});

test("a removal says what an administrator can still use, and a viewer never saw it", async () => {
  withTeam(theTeam());
  show();
  for (const [name, isTold] of [
    ["Tom Fischer", true],
    ["lena@example.com", false],
  ] as const) {
    await userEvent.click(await screen.findByRole("button", { name: `Remove ${name}` }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog.textContent!.includes("The open invitations that this person has sent will become invalid.")).toBe(isTold);
    expect(dialog.textContent!.includes("replace the link and the connections in Settings")).toBe(isTold);
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  }
});

test("a viewer reads everything, sees whom to ask, and can only leave", async () => {
  const people = theTeam().people.map((person) => ({ ...person, is_you: person.role === "viewer" }));
  withTeam(theTeam({ ...you("viewer", []), people }));
  show();
  expect(await screen.findByText(/If you want to invite people or change roles, ask Tom Fischer\.$/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Invite a person" })).toBeNull();
  expect(["omar@example.com", "Tom Fischer", "Mia Berg"].flatMap(buttonsOf)).toEqual([]);
  expect(buttonsOf("lena@example.com").map((button) => button.getAttribute("aria-label"))).toEqual(["Leave Example"]);
  await expectAccessible();
  await userEvent.click(screen.getByRole("button", { name: "Leave Example" }));
  // A viewer cannot invite anybody.
  expect((await screen.findByRole("alertdialog")).textContent).not.toContain("open invitations");
});

test("an administrator gives the two smaller roles, and asks an owner about the others", async () => {
  withTeam(theTeam({ ...you("admin", ["viewer", "helper"]), people: theTeam().people.map((person) => ({ ...person, is_you: person.role === "admin" })) }));
  show();
  expect(await screen.findByText(/If you want to manage administrators or owners, ask Mia Berg\.$/)).toBeTruthy();
  expect(buttonsOf("Mia Berg")).toEqual([]);
  expect(buttonsOf("Tom Fischer").map((button) => button.textContent)).toEqual(["Leave"]);
  expect(buttonsOf("lena@example.com").map((button) => button.textContent)).toEqual(["Change role", "Remove"]);
  await userEvent.click(screen.getByRole("button", { name: "Invite a person" }));
  expect(within(await screen.findByRole("dialog")).getAllByRole("radio")).toHaveLength(2);
  await userEvent.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await userEvent.click(screen.getByRole("button", { name: "Leave Example" }));
  expect((await screen.findByRole("alertdialog")).textContent).toContain("The open invitations that you have sent will become invalid.");
});

test("an open invitation can be withdrawn", async () => {
  const { changes } = withTeam(theTeam());
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Withdraw the invitation to omar@example.com" }));
  const dialog = await screen.findByRole("alertdialog", { name: "Withdraw the invitation to omar@example.com?" });
  expect(dialog.textContent).toContain("This person can no longer join Example with the current invitation.");
  await userEvent.click(within(dialog).getByRole("button", { name: "Withdraw" }));
  expect(changes()).toEqual([["POST", "/api/team/remove", { company_id: 1, email: "omar@example.com" }]]);
  expect(await screen.findByText("The invitation to omar@example.com was withdrawn.")).toBeTruthy();
});

test("the page says that the activity log is empty", async () => {
  withTeam(theTeam({ activity: [] }));
  show();
  expect(await screen.findByText("Nobody has started a repair, sent a task or changed a setting yet.")).toBeTruthy();
});

test("the last owner cannot leave, and learns what to do first", async () => {
  withTeam(theTeam());
  show();
  expect(await screen.findByText(/As the only owner, you have to make another person an owner before you can leave\.$/)).toBeTruthy();
  expect(buttonsOf("Mia Berg")).toEqual([]);
});

test("an owner can leave if the company has another one", async () => {
  withTeam(theTeam({ people: theTeam().people.map((person) => (person.name ? { ...person, role: "owner" } : person)) }));
  show();
  expect((await screen.findByText(/^Your role in Example is/)).textContent).toBe("Your role in Example is Owner. ");
  expect(buttonsOf("Mia Berg").map((button) => button.textContent)).toEqual(["Change role", "Leave"]);
});

test("the selected company stays in the address", async () => {
  answers((path) => {
    if (path === "/api/now") return aNow({ companies: twoCompanies });
    const id = Number(new URL(path, "http://localhost").searchParams.get("company_id"));
    return theTeam({ company: { id, name: `Company ${id}` } });
  });
  show();
  await userEvent.selectOptions(await screen.findByLabelText("Company"), "2");
  await screen.findByText(/^Your role in Company 2/);
  expect(location.search).toBe("?company=2");
});
