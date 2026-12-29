import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CardPage } from "../CardPage";
import { CardView } from "../CardView";
import { aCard, answers, aResult, expectAccessible, later, open, refused } from "./server";

const ID = "00000000-0000-4000-8000-000000000001";
const show = () => open(<CardPage />, `/card/${ID}`);

test("a click sends one answer, also if somebody clicks twice", async () => {
  const reply = later<unknown>();
  const { changes } = answers(() => reply.promise);
  const answered = vi.fn();
  render(<CardView card={aCard()} heading="h1" isMain onAnswer={answered} />);
  const button = screen.getByRole("button", { name: "Change the DNS server on 12 Macs" });
  await userEvent.dblClick(button);
  expect(changes()).toEqual([["POST", "/api/cards/c1/answer", { reply: "yes", text: "" }]]);
  // The focus would leave a button with "disabled".
  expect(button.getAttribute("aria-disabled")).toBe("true");
  expect(document.activeElement).toBe(button);
  await act(async () => reply.resolve(aCard({ state: "working" })));
  expect(answered).toHaveBeenCalledWith(expect.objectContaining({ state: "working" }));
});

test("a refused answer says why, and the card stays", async () => {
  answers(() => refused(409, { detail: "Tom has already answered this question." }));
  render(<CardView card={aCard()} heading="h1" isMain onAnswer={() => undefined} />);
  await userEvent.click(screen.getByRole("button", { name: "Not now" }));
  expect((await screen.findByRole("alert")).textContent).toBe("Tom has already answered this question.");
  expect(screen.getByRole("button", { name: "Change the DNS server on 12 Macs" })).toBeTruthy();
});

test("the question for an office has a visible label, and sends the name", async () => {
  const { changes } = answers(() => aCard({ state: "done" }));
  render(<CardView card={aCard({ kind: "name_place", yes: "Save name", asks_name: true })} heading="h1" isMain onAnswer={() => undefined} />);
  await userEvent.type(screen.getByLabelText("Office name"), "Berlin{Enter}");
  expect(changes()[0]![2]).toEqual({ reply: "yes", text: "Berlin" });
});

test("the text of a card is never HTML", () => {
  const { container } = render(
    <CardView card={aCard({ headline: "<img src=x onerror=alert(1)>" })} heading="h1" isMain onAnswer={() => undefined} />,
  );
  expect(container.querySelector("img")).toBeNull();
});

test("a text goes to the clipboard, and without the permission it appears", async () => {
  const report = "Our office Berlin was offline.";
  const user = userEvent.setup();
  render(<CardView card={aCard({ copy: { label: "Copy report", text: report } })} heading="h1" isMain onAnswer={() => undefined} />);
  await user.click(screen.getByRole("button", { name: "Copy report" }));
  expect(await screen.findByText("Copied.")).toBeTruthy();
  expect(await navigator.clipboard.readText()).toBe(report);
  vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new DOMException("", "NotAllowedError"));
  await user.click(screen.getByRole("button", { name: "Copy report" }));
  expect(await screen.findByText(`Deriba could not copy the text because your browser does not allow access to the clipboard. Select and copy the text yourself: ${report}`)).toBeTruthy();
});

test("a click without an answer of the server says that the action failed", async () => {
  answers(() => {
    throw new TypeError("Failed to fetch");
  });
  render(<CardView card={aCard()} heading="h1" isMain onAnswer={() => undefined} />);
  await userEvent.click(screen.getByRole("button", { name: "Not now" }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Deriba could not complete this action because the server is not responding. Check your internet connection and try again.",
  );
});

test("the page of a card has one heading in each state", async () => {
  let card = aCard();
  answers((path, sent) => {
    if (sent) card = aCard({ state: "working", yes: null, no: null, text: "The repair is in progress on all 12 Macs." });
    return path.startsWith(`/api/cards/${ID}`) || sent ? card : refused(404, {});
  });
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Problem");
  await screen.findByRole("heading", { level: 1, name: card.headline });
  await waitFor(() => expect(document.title).toBe("Berlin: 12 of 84 Macs cannot reach websites - Deriba"));
  await expectAccessible();
  await userEvent.click(screen.getByRole("button", { name: "Change the DNS server on 12 Macs" }));
  await waitFor(() => expect(screen.getAllByRole("status").map((status) => status.textContent)).toContain("The repair is in progress on all 12 Macs."));
  await expectAccessible();
  card = aResult({ answered_by: "Mia", headline: "Berlin: 12 of 84 Macs could not reach websites." });
  await act(() => vi.advanceTimersByTimeAsync(2_000));
  expect(screen.getAllByRole("heading").map((heading) => heading.textContent)).toEqual(["The internet connection is working again on all 12 Macs."]);
  expect(screen.getByText("Berlin: 12 of 84 Macs could not reach websites. Mia approved the repair.")).toBeTruthy();
  expect(document.title).toBe("Repaired: Berlin: 12 of 84 Macs could not reach websites - Deriba");
  await expectAccessible();
});

test("the card of an office that is online again does not mention a repair", async () => {
  const headline = "Berlin is online again after an outage of 12 minutes.";
  answers(() => aCard({ kind: "offline", state: "done", headline, text: "", yes: null, no: null }));
  show();
  await screen.findByRole("heading", { level: 1, name: headline });
  expect(within(screen.getByRole("article")).getByRole("status").textContent).toBe("");
  await expectAccessible();
});

test("the title of the tab does not end after an abbreviation in a name", async () => {
  answers(() => aCard({ kind: "offline", headline: "St. Gallen is offline, which affects 9 Macs.", yes: null, no: null }));
  show();
  await screen.findByRole("heading", { level: 1, name: "St. Gallen is offline, which affects 9 Macs." });
  await waitFor(() => expect(document.title).toBe("St. Gallen is offline, which affects 9 Macs - Deriba"));
});

test("a card that does not exist leads to Overview, because another attempt cannot succeed", async () => {
  answers(() => refused(404, { detail: "This problem or question does not exist any more, or it belongs to another company." }));
  show();
  expect((await screen.findByRole("alert")).textContent).toBe("This problem or question does not exist any more, or it belongs to another company.");
  expect(screen.getByRole("link", { name: "Go to Overview" }).getAttribute("href")).toBe("/app/");
  expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
});

test("a postponed card says until when, and still has its button", async () => {
  answers(() => aCard({ state: "declined", text: "If the problem still exists after December 28, 09:12, Deriba will ask about this repair again.", no: null, risk: "Internal servers may be unreachable during this time." }));
  show();
  await screen.findByText("If the problem still exists after December 28, 09:12, Deriba will ask about this repair again.");
  expect(screen.getByText("Internal servers may be unreachable during this time.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Change the DNS server on 12 Macs" })).toBeTruthy();
  await expectAccessible();
});

test("the message about a lost connection disappears when the server answers again", async () => {
  vi.useFakeTimers();
  let requests = 0;
  answers(() => {
    if (++requests === 2) throw new TypeError("Failed to fetch");
    return aCard({ state: "working", yes: null, no: null });
  });
  show();
  await act(() => vi.advanceTimersByTimeAsync(0));
  await act(() => vi.advanceTimersByTimeAsync(2_000));
  expect(screen.getByRole("alert").textContent).toBe(
    "Deriba could not load the latest data because the server is not responding. Check your internet connection and try again.",
  );
  await act(() => vi.advanceTimersByTimeAsync(2_000));
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a slow reading from before the click does not bring the question back", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const slow = later<unknown>();
  let polls = 0;
  answers((_, sent) => {
    if (sent) return aCard({ state: "declined", yes: null, no: null, text: "Deriba will not make this repair." });
    return ++polls === 2 ? slow.promise : aCard();
  });
  show();
  await screen.findByRole("button", { name: "Not now" });
  await act(() => vi.advanceTimersByTimeAsync(15_000));
  await userEvent.click(screen.getByRole("button", { name: "Not now" }));
  await screen.findByText("Deriba will not make this repair.");
  await act(async () => slow.resolve(aCard()));
  expect(screen.queryByRole("button", { name: "Change the DNS server on 12 Macs" })).toBeNull();
});

test("a hidden page reads nothing, and reads at once when it is visible again", async () => {
  vi.useFakeTimers();
  const { asked } = answers(() => aCard());
  show();
  await act(() => vi.advanceTimersByTimeAsync(0));
  const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  document.dispatchEvent(new Event("visibilitychange"));
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(asked).toHaveBeenCalledTimes(1);
  hidden.mockReturnValue(false);
  document.dispatchEvent(new Event("visibilitychange"));
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(asked).toHaveBeenCalledTimes(2);
  hidden.mockRestore();
});
