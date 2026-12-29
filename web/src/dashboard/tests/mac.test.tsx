import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { AlignedData, Options } from "uplot";
import type { OneMac } from "../api";
import { MacPage } from "../MacPage";
import { aCard, aMac, answers, aResult, aTask, expectAccessible, later, open, refused } from "./server";

/** The part of uPlot that a graph needs, because jsdom has no canvas. */
const { plots, Plot } = vi.hoisted(() => {
  const plots: InstanceType<typeof Plot>[] = [];
  class Plot {
    static tzDate = (date: Date) => date;
    cursor: { idx: number | null } = { idx: null };
    isDestroyed = false;
    constructor(
      public options: Options,
      public data: AlignedData,
    ) {
      plots.push(this);
    }
    setData(data: AlignedData) {
      this.data = data;
    }
    setSize() {}
    destroy() {
      this.isDestroyed = true;
    }
  }
  return { plots, Plot };
});
vi.mock("uplot", () => ({ default: Plot }));

beforeEach(() => {
  plots.length = 0;
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  vi.stubGlobal("matchMedia", () => ({ addEventListener: () => undefined, removeEventListener: () => undefined }));
});

const show = () => open(<MacPage />, "/app/mac/?id=5");
const secondsAgo = (seconds: number) => Math.round(Date.now() / 1000) - seconds;
const NOTHING_MEASURED = /^Deriba did not receive any measurements from this Mac for this period\./;

test("the page has its heading and the way back before the data arrive", async () => {
  answers(() => later().promise);
  show();
  expect(screen.getByRole("heading", { level: 1, name: "Mac" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Back to Macs" }).getAttribute("href")).toBe("/app/macs/");
  expect(screen.getByText("Loading")).toBeTruthy();
  await expectAccessible();
});

test("a repair without a card starts here, and its work and its result appear", async () => {
  const states = [
    aMac({ fix: "Restart Wi-Fi on this Mac", fix_risk: "This can interrupt calls for a moment." }),
    aMac({ card: aCard({ state: "working", yes: null, no: null, text: "The repair is in progress.", mac_ids: [5] }) }),
    aMac({ card: aResult({ text: "The internet connection is working again on Tom's Mac.", mac_ids: [5] }) }),
  ];
  let mac = states[0]!;
  const { changes } = answers((_, __, method) => {
    if (method === "POST") mac = states[1]!;
    return mac;
  });
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  await screen.findByText("This can interrupt calls for a moment.");
  await userEvent.click(screen.getByRole("button", { name: "Restart Wi-Fi on this Mac" }));
  expect(await screen.findByText("The repair is in progress.")).toBeTruthy();
  expect(changes().map(([method, path]) => [method, path])).toEqual([["POST", "/api/macs/5/fix"]]);
  mac = states[2]!;
  await act(() => vi.advanceTimersByTimeAsync(3_000));
  expect(screen.getByRole("heading", { name: "The internet connection is working again on Tom's Mac." })).toBeTruthy();
  // This page is the page of this Mac.
  expect(screen.queryByRole("link", { name: "View this Mac" })).toBeNull();
  await expectAccessible();
});

test("after a no, the page says how to pause the office", async () => {
  const tip =
    "To stop all questions, automatic repairs and notifications in Berlin until Monday, enter this instruction on the Overview page: pause in Berlin until Monday";
  let card = aCard();
  answers((_, sent) => {
    if (sent)
      return (card = aCard({
        state: "declined",
        text: "If the problem still exists after December 28, 09:12, Deriba will ask about this repair again.",
        no: null,
        tip,
      }));
    return aMac({ card: card.state === "open" ? card : null });
  });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Not now" }));
  expect(
    (
      await screen.findByText(`If the problem still exists after December 28, 09:12, Deriba will ask about this repair again. ${tip}`)
    ).getAttribute("role"),
  ).toBe("status");
});

test("a log line shows its whole time in the zone of the company", async () => {
  const log = [
    { at: "2025-12-24T10:00:00Z", day: "2025-12-24", until: "2025-12-26T11:00:00Z", text: "Tom's Mac had a weak Wi-Fi signal." },
    { at: null, day: "2025-12-20", until: null, text: "Deriba restarted Wi-Fi on Tom's Mac. The connection returned after 14 seconds." },
    ...Array.from({ length: 10 }, (_, index) => ({ at: "2025-12-19T10:00:00Z", day: "2025-12-19", until: null, text: `Older line ${index}` })),
  ];
  answers(() => aMac({ log }));
  show();
  await screen.findByText("Tom's Mac had a weak Wi-Fi signal.");
  expect(screen.getAllByRole("time").slice(0, 2).map((time) => time.textContent)).toEqual(["Dec 24, 2025 11:00 to Dec 26, 2025 12:00", "Dec 20, 2025"]);
  expect(screen.queryByText("Older line 9")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Show all 12 entries" }));
  expect(screen.getByText("Older line 9")).toBeTruthy();
  expect(screen.getByText(/^If the Mac was not in an office, you can see only the day of the problems and repairs/)).toBeTruthy();
});

test("a history with all times does not mention missing times", async () => {
  const log = [{ at: "2025-12-24T10:00:00Z", day: "2025-12-24", until: null, text: "Tom's Mac had a weak Wi-Fi signal." }];
  answers(() => aMac({ log }));
  show();
  await screen.findByText("Tom's Mac had a weak Wi-Fi signal.");
  expect(screen.queryByText(/^If the Mac was not in an office/)).toBeNull();
});

test("the option for a server explains what the company then sees", async () => {
  answers(() => aMac({ is_portable: false }));
  show();
  const option = await screen.findByRole("checkbox", { name: "This Mac is a server" });
  expect(document.getElementById(option.getAttribute("aria-describedby")!)!.textContent).toContain(
    "Your company can see the measurements of a server and the exact times of its problems even if the server is not in an office.",
  );
});

test("each target has its own graph with a sentence and a table", async () => {
  const at = [secondsAgo(7200), secondsAgo(7140), secondsAgo(60)];
  const lines = [
    { target: "Google", at, lost: [0, 40, 0], milliseconds: [18, null, 22] },
    { target: "Router", at, lost: [0, 0, 0], milliseconds: [2, 2, 2] },
  ];
  answers(() => aMac({ lines }));
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  await screen.findByText("Packet loss: none");
  expect(screen.getAllByRole("figure")).toHaveLength(4);
  const measurements = within(screen.getByRole("region", { name: "Measurements" }));
  expect(measurements.getAllByRole("heading", { level: 3 }).map((heading) => heading.textContent)).toEqual(["Router", "Google"]);
  expect(measurements.getByText(/^Round-trip time: 20 ms on average, up to 22 ms/)).toBeTruthy();
  await userEvent.click(screen.getByText("Show the hourly averages as a table"));
  expect(screen.getByRole("columnheader", { name: "Google, round-trip time" })).toBeTruthy();
  expect(measurements.getAllByRole("row").length).toBeGreaterThan(1);
  await expectAccessible();

  // A finger or a mouse shows one moment on all graphs.
  act(() => {
    const google = plots[2]!;
    google.cursor.idx = 1;
    (google.options.hooks!.setCursor![0] as (plot: unknown) => void)(google);
  });
  expect(measurements.getByText(/^Packet loss: 40% \(/)).toBeTruthy();

  // New measurements move the graph on, and do not make a new one.
  lines[0]!.at = [...at.slice(1), secondsAgo(0)];
  await act(() => vi.advanceTimersByTimeAsync(15_000));
  expect(plots).toHaveLength(4);
  expect(plots[2]!.data[0]).toEqual(lines[0]!.at);
});

test("a range and the way to earlier times need no mouse", async () => {
  const at = [secondsAgo(26 * 3600), secondsAgo(60)];
  const { asked } = answers(() => aMac({ lines: [{ target: "Router", at, lost: [70, 0], milliseconds: [9, 2] }] }));
  show();
  await screen.findByText("Packet loss: none");
  expect(screen.getByRole("button", { name: "Later" }).getAttribute("aria-disabled")).toBe("true");
  screen.getByRole("button", { name: "Earlier" }).focus();
  await userEvent.keyboard("{Enter}");
  // Until the answer arrives, the document contains only the last 24 hours.
  expect(screen.queryByText(NOTHING_MEASURED)).toBeNull();
  await screen.findByText(/^Packet loss: 70% on average/);
  expect(asked.mock.calls.at(-1)![0]).toBe("/api/macs/5?hours=48");
  expect(screen.getByRole("link", { name: "Export as CSV" }).getAttribute("href")).toBe("/api/macs/5/export?hours=48");
  await userEvent.click(screen.getByRole("button", { name: "Later" }));
  await screen.findByText("Packet loss: none");
  // The button still has the focus, although it can do nothing more.
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Later" }));
  await userEvent.click(screen.getByRole("button", { name: "7 days" }));
  expect(screen.getByRole("button", { name: "7 days", pressed: true })).toBeTruthy();
  expect(await screen.findByText("Show the daily averages as a table")).toBeTruthy();
  await waitFor(() => expect(asked.mock.calls.at(-1)![0]).toBe("/api/macs/5?hours=168"));
});

test("a year with many targets fits on the page", async () => {
  const at = Array.from({ length: 8760 }, (_, index) => secondsAgo((8760 - index) * 3600));
  const lines = Array.from({ length: 24 }, (_, index) => ({ target: `Server ${index}`, at, lost: at.map(() => 0), milliseconds: at.map(() => 700) }));
  answers(() => aMac({ lines }));
  show();
  await screen.findByRole("button", { name: "1 year" });
  await userEvent.click(screen.getByRole("button", { name: "1 year" }));
  expect((await screen.findAllByText("Packet loss: none")).length).toBe(24);
});

test("a Mac at home shows no measurements", async () => {
  answers(() => aMac({ is_private: true, place: "Home" }));
  show();
  expect((await screen.findByText(/^This Mac is at a location that nobody has named as an office\./)).textContent).toContain(
    "does not send the measurements to your company",
  );
  expect(screen.queryByRole("link", { name: "Export as CSV" })).toBeNull();
  await expectAccessible();
});

test("a Mac that did not send any measurements gets an explanation", async () => {
  answers(() => aMac());
  show();
  expect(await screen.findByText(NOTHING_MEASURED)).toBeTruthy();
  expect(screen.queryByRole("figure")).toBeNull();
});

test("a removal says what follows, and only somebody with the permission sees it", async () => {
  let may = aMac().may;
  answers(() => aMac({ may }));
  const page = show();
  await userEvent.click(await screen.findByRole("button", { name: "Remove this Mac" }));
  const dialog = await screen.findByRole("alertdialog", { name: "Remove Toms-MacBook from Example?" });
  // The server refuses a removed Mac that uses the previous link.
  expect(dialog.textContent).toContain("replace the link in Settings, under Add Macs, and open the new link on the Mac");
  await expectAccessible();
  page.unmount();

  may = ["repair", "ask"];
  show();
  await screen.findByRole("heading", { level: 1, name: "Toms-MacBook" });
  expect(screen.queryByRole("button", { name: "Remove this Mac" })).toBeNull();
  expect(screen.queryByRole("checkbox")).toBeNull();
});

test("the server option shows its result and its error beside the checkbox", async () => {
  let isDown = true;
  let is_server = false;
  const { changes } = answers((_, sent) => {
    if (sent && isDown) return refused(500, {});
    if (sent) is_server = sent.is_server as boolean;
    return aMac({ is_portable: false, is_server });
  });
  show();
  const details = within(await screen.findByRole("region", { name: "Details" }));
  await userEvent.click(details.getByRole("checkbox", { name: "This Mac is a server" }));
  expect((await details.findByRole("alert")).textContent).toBe(
    "Deriba could not complete this action because the server reported an error. Try again in a minute.",
  );
  isDown = false;
  await userEvent.click(details.getByRole("checkbox"));
  expect((await details.findByText("Saved.")).getAttribute("role")).toBe("status");
  expect(details.getByRole<HTMLInputElement>("checkbox").checked).toBe(true);
  expect(changes().at(-1)).toEqual(["PATCH", "/api/macs/5", { is_server: true }]);
  await expectAccessible();
});

test("a failed request for another period displays the reason instead of an empty period", async () => {
  answers((path) => (path.endsWith("hours=48") ? refused(500, {}) : aMac()));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Earlier" }));
  const measurements = within(screen.getByRole("region", { name: "Measurements" }));
  expect((await measurements.findByRole("alert")).textContent).toBe(
    "Deriba could not load the latest data because the server reported an error. Try again in a minute.",
  );
  expect(screen.getAllByRole("alert")).toHaveLength(1);
  expect(measurements.queryByText(NOTHING_MEASURED)).toBeNull();
});

const agents: OneMac["agents"] = { names: ["claude", "codex"], level: "change", is_ready: true };

test("a task goes to the selected agent, and its answer appears", async () => {
  let tasks: OneMac["tasks"] = [];
  const { changes } = answers((_, sent) => {
    if (sent)
      tasks = [aTask({ agent_name: "Codex", state: "running", state_text: "Codex is working on the task.", answer: "", can_stop: true })];
    return sent ? tasks[0] : aMac({ agents, tasks });
  });
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  await screen.findByRole("heading", { name: "Tasks for Claude Code and Codex" });
  await expectAccessible();
  await userEvent.click(screen.getByRole("radio", { name: "Codex" }));
  await userEvent.type(screen.getByLabelText("Task for Codex"), "Why does the build fail?");
  await userEvent.dblClick(screen.getByRole("button", { name: "Send task" }));
  expect(changes()).toEqual([["POST", "/api/macs/5/tasks", { agent: "codex", text: "Why does the build fail?" }]]);
  expect((await screen.findByText("Codex is working on the task.")).getAttribute("role")).toBe("status");
  expect(screen.getByRole("button", { name: "Stop task" })).toBeTruthy();
  tasks = [aTask({ answer: "Line one.\n<b>Line two.</b>" })];
  await act(() => vi.advanceTimersByTimeAsync(3_000));
  // The answer comes from a program, so it is never HTML.
  expect(screen.getByText(/Line one\./).textContent).toBe("Line one.\n<b>Line two.</b>");
  await expectAccessible();
});

test("a proposal changes nothing before a person has read what will happen", async () => {
  const proposal = "I would set the version of vite to 8.0.1 in package.json.";
  const { changes } = answers(() => aMac({ agents, tasks: [aTask({ proposal, can_approve: true })] }));
  show();
  expect(await screen.findByText(proposal)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Approve proposal" }));
  const dialog = await screen.findByRole("alertdialog", { name: "Allow Claude Code to change files on Toms-MacBook?" });
  expect(dialog.textContent).toContain("because Deriba cannot undo the changes");
  expect(document.activeElement).toBe(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(changes()).toEqual([]);
  await expectAccessible();
  await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
  expect(changes().map(([method, path]) => [method, path])).toEqual([["POST", "/api/tasks/t1/approve"]]);
});

test("an approved change shows what it carries out", async () => {
  answers(() =>
    aMac({
      agents,
      tasks: [
        aTask({
          id: "t2",
          level: "change",
          text: "Set the version of vite.",
          state: "running",
          state_text: "Claude Code is working on the task.",
          answer: "",
        }),
      ],
    }),
  );
  show();
  const task = within(await screen.findByRole("article", { name: "Approved proposal" }));
  expect(task.getByText("Set the version of vite.")).toBeTruthy();
  expect(task.getByText(/^Mia approved this proposal of Claude Code \(Dec 27(, 2026)? 10:00\)\.$/)).toBeTruthy();
});

test("without a yes on the Mac, one sentence says how to give it", async () => {
  let mac = aMac();
  answers(() => mac);
  const page = show();
  expect((await screen.findByText(/^Deriba does not accept tasks for this Mac yet\./)).textContent).toBe(
    "Deriba does not accept tasks for this Mac yet. If you installed Deriba with the configuration profile of your company, allow tasks in Settings, under Add Macs, and upload the new profile to your device management. Otherwise, the user of the Mac has to enter deriba agents allow in Terminal.",
  );
  expect(screen.queryByRole("button", { name: "Send task" })).toBeNull();
  await expectAccessible();
  page.unmount();
  mac = aMac({ agents: { ...agents!, is_ready: false } });
  show();
  expect(await screen.findByText(/^Deriba cannot start tasks at the moment, because the Mac is asleep/)).toBeTruthy();
});

test("a Mac without Claude Code and Codex has an explanation instead of the form", async () => {
  answers(() => aMac({ agents: { ...agents!, names: [] } }));
  show();
  expect(await screen.findByText(/^Deriba did not find either of these programs on the Mac\./)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Send task" })).toBeNull();
});

test("somebody without the permission sees that there was a task, and no empty heading", async () => {
  const tasks = [aTask({ text: "", answer: "" }), aTask({ id: "t2", level: "change", text: "", answer: "", asked_by: "" })];
  answers(() => aMac({ agents, may: ["repair", "ask"], tasks }));
  show();
  const task = await screen.findByRole("article", { name: "Task for Claude Code" });
  expect(task.textContent).toContain("Mia sent this task to Claude Code (");
  expect(screen.getByText(/^Somebody with a deleted account approved this proposal of Claude Code/)).toBeTruthy();
  expect(screen.getByText(/^Only administrators and owners can read the texts of these tasks/)).toBeTruthy();
  expect([...document.querySelectorAll(".as-written")].filter((text) => !text.textContent)).toEqual([]);
  expect(screen.queryByRole("button", { name: "Send task" })).toBeNull();
  await expectAccessible();
});

test("a Mac without a seat does not look like one without problems", async () => {
  answers(() => aMac({ is_outside_plan: true, state: "Does not have a seat" }));
  show();
  expect(
    await screen.findByText(/^You cannot see the measurements and the history of this Mac because it does not have a seat\./),
  ).toBeTruthy();
  expect(screen.getAllByRole("heading").map((heading) => heading.textContent)).toEqual(["Toms-MacBook", "Details"]);
  expect(screen.getByRole("button", { name: "Remove this Mac" })).toBeTruthy();
  await expectAccessible();
});

test("a Mac that somebody removed does not leave an empty page", async () => {
  answers(() => refused(404, { detail: "This Mac does not exist, or somebody has removed it from the company." }));
  show();
  expect((await screen.findByRole("alert")).textContent).toBe("This Mac does not exist, or somebody has removed it from the company.");
  expect(screen.getByRole("link", { name: "Back to Macs" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  await expectAccessible();
});
