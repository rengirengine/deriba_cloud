import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Mac } from "../api";
import { MacPage } from "../MacPage";
import { matches, sheet, sorted } from "../macs";
import { MacsPage } from "../MacsPage";
import { aCard, aMac, answers, expectAccessible, later, open, refused } from "./server";

const anna = aMac({ id: 1, name: "Annas-MacBook", person: "Anna Weber", os_version: "26.10", has_problem: true, state: "Cannot reach websites" });
const mini = aMac({ id: 2, name: "mini-1", person: "", os_version: "26.2" });
const tom = aMac({ id: 3, name: "Toms-MacBook", place: "Home", os_version: "26.10", is_on: false, state: "Asleep, turned off or offline", last_contact_at: "2026-12-01T09:00:00Z" });
const macs: Mac[] = [anna, mini, tom];

const show = (address = "/app/macs/") => open(<MacsPage />, address);
const names = () => screen.getAllByRole("rowheader").map((cell) => within(cell).getByRole("link").textContent);

test("the page has its heading before the list arrives", async () => {
  answers(() => later().promise);
  show();
  expect(screen.getByRole("heading", { level: 1, name: "Macs" })).toBeTruthy();
  expect(screen.getByText("Loading")).toBeTruthy();
  await expectAccessible();
});

test("without a Mac, the page leads to the way to add one", async () => {
  answers(() => []);
  show();
  expect(await screen.findByText(/^Your company has not added any Macs yet\./)).toBeTruthy();
  expect(screen.getByRole("link", { name: "Add Macs" }).getAttribute("href")).toBe("/app/");
  expect(screen.queryByRole("searchbox")).toBeNull();
  await expectAccessible();
});

test("the name of a Mac is a link, so the keyboard reaches it", async () => {
  answers(() => macs);
  show();
  const link = await screen.findByRole("link", { name: "Annas-MacBook" });
  expect(link.getAttribute("href")).toBe("/app/mac/?id=1");
  expect(link.closest("th")!.getAttribute("scope")).toBe("row");
  // On a phone, the hidden columns stand below the name.
  expect(link.closest("th")!.textContent).toContain("Anna Weber, Berlin, macOS 26.10, Deriba 1.0");
  expect(screen.getByRole("table", { name: /^Macs/ })).toBeTruthy();
  await expectAccessible();
});

test("the buttons above the table show how many Macs they have", async () => {
  answers(() => macs);
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Problems 1" }));
  expect(names()).toEqual(["Annas-MacBook"]);
  expect(screen.getByRole("button", { name: "Problems 1", pressed: true })).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Online 2" }));
  expect(names()).toEqual(["Annas-MacBook", "mini-1"]);
  expect(location.search).toBe("?state=on");
  await userEvent.click(screen.getByRole("button", { name: "All 3" }));
  expect(location.search).toBe("");
});

test("the headers sort with the keyboard, and a narrow page has a choice for it", async () => {
  answers(() => macs);
  show();
  (await screen.findByRole("button", { name: "macOS" })).focus();
  await userEvent.keyboard("{Enter}");
  expect(names()).toEqual(["mini-1", "Annas-MacBook", "Toms-MacBook"]);
  expect(screen.getByRole("columnheader", { name: "macOS" }).getAttribute("aria-sort")).toBe("ascending");
  await userEvent.keyboard("{Enter}");
  expect(names()).toEqual(["Annas-MacBook", "Toms-MacBook", "mini-1"]);
  expect(screen.getByRole("columnheader", { name: "macOS" }).getAttribute("aria-sort")).toBe("descending");
  await expectAccessible();
  await userEvent.selectOptions(screen.getByLabelText("Sort by"), "Mac");
  expect(names()).toEqual(["Annas-MacBook", "mini-1", "Toms-MacBook"]);
});

test("the way back from a Mac keeps the search and the view", async () => {
  answers((path) => (path === "/api/macs" ? macs : anna));
  const list = show("/app/macs/?state=on");
  await userEvent.type(await screen.findByLabelText("Search"), "anna berlin");
  expect(names()).toEqual(["Annas-MacBook"]);
  expect(screen.getByText("1 of 3 Macs")).toBeTruthy();
  list.unmount();
  open(<MacPage />, "/app/mac/?id=1");
  expect((await screen.findByRole("link", { name: "Back to Macs" })).getAttribute("href")).toBe("/app/macs/?state=on&q=anna+berlin");
});

test("a search without a result says so", async () => {
  answers(() => macs);
  show("/app/macs/?q=paris");
  expect(await screen.findByText(/^None of your Macs match your search\. You can search for the name/)).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
  expect(screen.queryByRole("button", { name: "Export as CSV" })).toBeNull();
  await expectAccessible();
});

test("a filter without a result names the filter", async () => {
  answers((path) => (path === "/api/cards/c1" ? aCard({ mac_ids: [9] }) : [tom]));
  const list = show("/app/macs/?state=problem");
  expect(await screen.findByText("None of your Macs have a connection problem at the moment.")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Online 0" }));
  expect(screen.getByText("None of your Macs are online at the moment.")).toBeTruthy();
  list.unmount();
  show("/app/macs/?card=c1");
  expect(await screen.findByText("The affected Macs no longer belong to your company.")).toBeTruthy();
});

test("the link of a card shows only its Macs", async () => {
  answers((path) => (path === "/api/cards/c1" ? aCard({ mac_ids: [1, 3] }) : macs));
  show("/app/macs/?card=c1");
  await screen.findByText(/^Macs with this problem: Berlin/);
  expect(names()).toEqual(["Annas-MacBook", "Toms-MacBook"]);
  await expectAccessible();
  await userEvent.click(screen.getByRole("button", { name: "Show all Macs" }));
  expect(names()).toHaveLength(3);
  expect(location.search).toBe("");
});

test("the link of an unavailable card offers all Macs", async () => {
  answers((path) => (path === "/api/macs" ? macs : refused(404, { detail: "This problem or question does not exist any more, or it belongs to another company." })));
  show("/app/macs/?card=c1");
  expect((await screen.findByRole("alert")).textContent).toBe("This problem or question does not exist any more, or it belongs to another company.");
  expect(screen.queryByText(/^None of |no longer belong to your company/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Show all Macs" }));
  expect(names()).toHaveLength(3);
});

test("a long list begins with its first part", async () => {
  answers(() => Array.from({ length: 450 }, (_, index) => ({ ...mini, id: index + 1, name: `mini-${index}` })));
  show();
  const all = await screen.findByRole("button", { name: "Show all 450 Macs" });
  expect(names()).toHaveLength(200);
  await userEvent.click(all);
  expect(names()).toHaveLength(450);
});

test("the company stands in the table only if there are several", async () => {
  let found = macs;
  answers(() => found);
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  await screen.findByRole("table");
  expect(screen.queryByRole("columnheader", { name: "Company" })).toBeNull();
  found = [anna, { ...tom, company: "Muster" }];
  await act(() => vi.advanceTimersByTimeAsync(10_000));
  await waitFor(() => expect(screen.getByRole("columnheader", { name: "Company" })).toBeTruthy());
});

test("every word of a search has to appear somewhere", () => {
  expect(matches(anna, "anna berlin")).toBe(true);
  expect(matches(anna, "  ")).toBe(true);
  expect(matches(anna, "anna paris")).toBe(false);
});

test("versions have the order of numbers, and equal rows keep the order of the server", () => {
  expect(sorted(macs, "os_version", false).map((mac) => mac.id)).toEqual([2, 1, 3]);
  expect(sorted(macs, "os_version", true).map((mac) => mac.id)).toEqual([1, 3, 2]);
});

test("the export has all columns, no name becomes a formula, and Excel reads all letters", () => {
  const row = aMac({ name: '=HYPERLINK("https://example.com")', person: "Jürgen Groß", last_contact_at: "2026-12-27T09:00:00Z" });
  expect(sheet([row])).toBe(
    [
      '\uFEFF"Mac","User","Status","Office","Company","Model","macOS","Deriba","Last report"',
      `"'=HYPERLINK(""https://example.com"")","Jürgen Groß","Connection is working","Berlin","Example","Mac15,12","26.2","1.0","2026-12-27T09:00:00Z"`,
    ].join("\r\n"),
  );
});
