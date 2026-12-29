import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Answer, Card } from "../api";
import { NowPage } from "../NowPage";
import { aCard, aCompany, aNow, answers, anAnswer, aResult, expectAccessible, later, open, refused, twoCompanies } from "./server";

const show = () => open(<NowPage />, "/app/");
const field = () => screen.getByLabelText<HTMLTextAreaElement>("Question or instruction");

async function ask(text: string) {
  await screen.findByRole("button", { name: "Send" });
  await userEvent.type(field(), text);
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
}

const whoseMac = anAnswer({ text: "Whose Mac has the problem?", choices: [{ label: "Tom", mac_id: 5, text: "Zoom was bad at 3" }] });

test("a new question removes the old answer, and shows that Deriba works", async () => {
  const second = later<Answer>();
  answers((path, sent) => {
    if (path !== "/api/ask") return aNow();
    return sent!.text === "Anna has no internet"
      ? anAnswer({ text: "Anna's Wi-Fi connection was unstable. The office network did not cause the problem.", copy: "Hi Anna" })
      : second.promise;
  });
  show();
  await ask("Anna has no internet");
  await screen.findByText("Anna's Wi-Fi connection was unstable. The office network did not cause the problem.");
  expect(screen.getByText("You wrote: Anna has no internet")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Copy message" })).toBeTruthy();
  await expectAccessible();

  await ask("Tom has no internet");
  // Otherwise a hurried person sends the reply about Anna to Tom.
  expect(screen.queryByRole("button", { name: "Copy message" })).toBeNull();
  expect(screen.queryByText("Anna's Wi-Fi connection was unstable. The office network did not cause the problem.")).toBeNull();
  expect(screen.getByText("You wrote: Tom has no internet")).toBeTruthy();
  expect(screen.getByText("Deriba is examining the measurements of your Macs.").closest("[role=status]")).toBeTruthy();
  await expectAccessible();
  await act(async () =>
    second.resolve(anAnswer({ text: "The internet provider in Berlin had a problem at 15:00. The problem affected 12 Macs." })),
  );
  expect(screen.getByText("The internet provider in Berlin had a problem at 15:00. The problem affected 12 Macs.")).toBeTruthy();
});

test("the next complaint stays in the field while the first one is on its way", async () => {
  const answer = later<Answer>();
  answers((path) => (path === "/api/ask" ? answer.promise : aNow()));
  show();
  await ask("Anna has no internet");
  expect(field().value).toBe("");
  await userEvent.type(field(), "Tom has no internet");
  await act(async () => answer.resolve(whoseMac));
  expect(field().value).toBe("Tom has no internet");
  await userEvent.click(screen.getByRole("button", { name: "Tom" }));
  expect(field().value).toBe("Tom has no internet");
});

test("after ten seconds, the person can stop waiting and keeps the text", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  answers((path) => (path === "/api/ask" ? undefined : aNow()));
  const quick = window.fetch;
  vi.stubGlobal("fetch", (path: string, options: RequestInit) =>
    path === "/api/ask"
      ? new Promise((_, reject) => options.signal!.addEventListener("abort", () => reject(new DOMException("", "AbortError"))))
      : quick(path, options),
  );
  show();
  await ask("Anna has no internet");
  expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  await act(() => vi.advanceTimersByTimeAsync(10_000));
  expect(screen.getByText("Deriba is examining the measurements of your Macs. The answer can take up to a minute.")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(field().value).toBe("Anna has no internet"));
  expect(screen.queryByText(/examining the measurements/)).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a refused question says why, and the text returns", async () => {
  answers((path) => (path === "/api/ask" ? refused(403, { detail: "Only the help desk, administrators and owners can ask Deriba questions. Ask Mia." }) : aNow()));
  show();
  await ask("Anna has no internet");
  expect((await screen.findByRole("alert")).textContent).toBe("Only the help desk, administrators and owners can ask Deriba questions. Ask Mia.");
  expect(field().value).toBe("Anna has no internet");
});

test("the examples show only what the person may order, and only fill the field", async () => {
  const { changes } = answers(() => aNow({ companies: [aCompany({ may: ["repair", "ask"] })] }));
  show();
  const example = "Why was Anna's connection interrupted at 3 pm?";
  await userEvent.click(await screen.findByRole("button", { name: example }));
  // This person cannot give instructions.
  const field = screen.getByLabelText<HTMLTextAreaElement>("Question");
  expect(field.value).toBe(example);
  expect(document.activeElement).toBe(field);
  await userEvent.clear(field);
  expect(screen.getByRole("button", { name: "Report about the last outage for our internet provider" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Pause repairs in Berlin until Monday" })).toBeNull();
  expect(changes()).toEqual([]);
});

test("the complaint stays in the field until the Mac is known", async () => {
  const { changes } = answers((path, sent) => {
    if (path !== "/api/ask") return aNow();
    return sent!.mac_id === 5
      ? anAnswer({ text: "Tom's Wi-Fi connection was unstable. The office network did not cause the problem." })
      : whoseMac;
  });
  show();
  await ask("Zoom was bad at 3");
  const choice = await screen.findByRole("button", { name: "Tom" });
  expect(field().value).toBe("Zoom was bad at 3");
  await expectAccessible();
  await userEvent.click(choice);
  await screen.findByText("Tom's Wi-Fi connection was unstable. The office network did not cause the problem.");
  expect(field().value).toBe("");
  // The choice has gone, and the keyboard goes on from the same place.
  expect(document.activeElement).toBe(screen.getByRole("region", { name: "Ask Deriba" }));
  expect(changes().map(([, , body]) => body)).toEqual([
    { text: "Zoom was bad at 3", mac_id: null, company_id: 1 },
    { text: "Zoom was bad at 3", mac_id: 5, company_id: 1 },
  ]);
});

test("Undo takes back all rules of an answer, in the company of the question", async () => {
  const answer = later<Answer>();
  const { changes } = answers((path) => (path === "/api/ask" ? answer.promise : path === "/api/now" ? aNow({ companies: twoCompanies }) : { ok: true }));
  show();
  await ask("pause mini-1 and mini-2 until Friday");
  // The answer comes after the person selected another company.
  await userEvent.selectOptions(screen.getByLabelText("Company"), "2");
  await act(async () =>
    answer.resolve(
      anAnswer({
        text: "Deriba has paused automatic repairs and notifications on mini-1 and mini-2 until Friday, 07:00.",
        rule_ids: [7, 8],
      }),
    ),
  );
  await userEvent.click(screen.getByRole("button", { name: "Undo" }));
  await screen.findByText("Deriba no longer follows your last instruction.");
  expect(changes().at(-1)).toEqual(["POST", "/api/settings", { company_id: 1, withdraw_rules: [7, 8] }]);
  expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
});

test("an answer disappears with its company", async () => {
  answers((path) =>
    path === "/api/ask" ? anAnswer({ text: "The pause of the automatic repairs has ended." }) : aNow({ companies: twoCompanies }),
  );
  show();
  await ask("continue");
  await screen.findByText("The pause of the automatic repairs has ended.");
  await userEvent.selectOptions(screen.getByLabelText("Company"), "2");
  expect(screen.queryByText("The pause of the automatic repairs has ended.")).toBeNull();
});

test("a person who was removed from a company asks the other one", async () => {
  let companies = twoCompanies;
  const { changes } = answers((path) => (path === "/api/ask" ? anAnswer() : aNow({ companies })));
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  await screen.findByLabelText("Company");
  companies = [twoCompanies[1]!];
  await act(() => vi.advanceTimersByTimeAsync(5_000));
  await ask("Zoom is bad");
  expect(changes()[0]![2].company_id).toBe(2);
});

test("the card in an answer shows its result, also if the list never had it", async () => {
  let card: Card = aCard();
  answers((path) => {
    if (path === "/api/ask") return anAnswer({ text: "At the moment, Tom's Mac has a weak Wi-Fi signal.", card });
    if (path === "/api/cards/c1/answer")
      return (card = aCard({ state: "working", yes: null, no: null, text: "The repair is in progress on all 12 Macs." }));
    return path === "/api/cards/c1" ? card : aNow();
  });
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  await ask("Tom has no internet");
  const region = within(screen.getByRole("region", { name: "Ask Deriba" }));
  await userEvent.click(await region.findByRole("button", { name: "Change the DNS server on 12 Macs" }));
  await region.findByText("The repair is in progress on all 12 Macs.");
  card = aResult();
  await act(() => vi.advanceTimersByTimeAsync(2_000));
  expect(region.getByRole("heading", { name: "The internet connection is working again on all 12 Macs." })).toBeTruthy();
  expect(region.getByRole("button", { name: "Undo" })).toBeTruthy();
});

test("a late reply of a card does not replace a newer answer", async () => {
  const reply = later<Card>();
  answers((path, sent) => {
    if (path === "/api/cards/c1/answer") return reply.promise;
    if (path === "/api/cards/c1") return aCard();
    if (path !== "/api/ask") return aNow();
    return sent!.text === "first" ? anAnswer({ text: "The first answer.", card: aCard() }) : anAnswer({ text: "The second answer." });
  });
  show();
  await ask("first");
  await userEvent.click(await screen.findByRole("button", { name: "Change the DNS server on 12 Macs" }));
  await ask("second");
  await screen.findByText("The second answer.");
  await act(async () => reply.resolve(aCard({ state: "working", yes: null, no: null })));
  expect(screen.queryByText("The first answer.")).toBeNull();
  expect(screen.queryByRole("article")).toBeNull();
});
