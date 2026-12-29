import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { matches } from "../macs";
import { NowPage } from "../NowPage";
import { aCard, aCompany, aMac, aNow, answers, aResult, expectAccessible, later, open, refused, theSettings, twoCompanies } from "./server";

const show = () => open(<NowPage />, "/app/");
const isBefore = (one: Element, other: Element) => Boolean(one.compareDocumentPosition(other) & Node.DOCUMENT_POSITION_FOLLOWING);
const mainButtons = () => screen.getAllByRole("button").filter((button) => button.classList.contains("main"));

test("the page has its headings before the data arrive", async () => {
  answers(() => later().promise);
  show();
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Overview");
  expect(screen.getByText("Loading")).toBeTruthy();
  await expectAccessible();
});

test("a page without an answer says what to do, and tries again", async () => {
  let isDown = true;
  answers(() => {
    if (isDown) throw new TypeError("Failed to fetch");
    return aNow();
  });
  show();
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Deriba could not load the latest data because the server is not responding. Check your internet connection and try again.",
  );
  await expectAccessible();
  isDown = false;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Deriba did not detect any problems.", { selector: "section p" })).toBeTruthy();
  await waitFor(() => expect(document.title).toBe("Deriba did not detect any problems"));
  await expectAccessible();
});

test("the headline says the worst problem once, and its card has the only main button", async () => {
  const headline = "Berlin: 12 of 84 Macs cannot reach websites.";
  const question = aCard({
    id: "c2",
    kind: "name_place",
    headline: "9 Macs use the same network. Does this network belong to an office?",
    yes: "Save name",
    no: "Not an office",
    asks_name: true,
  });
  const invitations = [{ id: 7, company: "Muster", inviter: "eve@example.com" }];
  answers(() => aNow({ headline, cards: [aCard({ headline }), question], invitations }));
  show();
  expect(await screen.findAllByRole("heading", { name: headline })).toHaveLength(1);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Overview");
  await waitFor(() => expect(document.title).toBe("Berlin: 12 of 84 Macs cannot reach websites - Deriba"));
  expect(mainButtons().map((button) => button.textContent)).toEqual(["Change the DNS server on 12 Macs"]);

  // A question and an invitation can wait, so the box comes first.
  const box = screen.getByLabelText("Question or instruction");
  const [problem, last, invitation] = screen.getAllByRole("article");
  expect(isBefore(problem!, box)).toBe(true);
  expect(isBefore(box, last!)).toBe(true);
  expect(last!.textContent).toContain("Does this network belong to an office?");
  expect(invitation!.textContent).toContain("eve@example.com invited you to join Muster.");
  await expectAccessible();
});

test("only the worst problem and the first one with an answer have cards, and the others are links", async () => {
  const offline = aCard({ id: "o", kind: "offline", headline: "Munich is offline, which affects 9 Macs.", yes: null, no: null });
  const slow = aCard({ id: "s", headline: "Paris: 3 of 12 Macs have a slow VPN connection.", yes: null, no: null });
  // Only somebody else can answer this one.
  const foreign = aCard({
    id: "f",
    headline: "Muster: 4 Macs have a slow VPN connection.",
    yes: null,
    no: null,
    ask_whom: "Only the help desk, administrators and owners can start or undo repairs. Ask Jonas.",
  });
  answers(() =>
    aNow({
      headline: offline.headline,
      cards: [offline, slow, foreign, aCard(), aCard({ id: "c3", headline: "Rome: 2 of 9 Macs load websites slowly." })],
    }),
  );
  show();
  await screen.findByRole("heading", { name: offline.headline });
  expect(screen.getAllByRole("article").map((card) => within(card).getByRole("heading").textContent)).toEqual([offline.headline, aCard().headline]);
  expect(screen.getByRole("link", { name: slow.headline }).getAttribute("href")).toBe("/card/s");
  expect(screen.getByRole("link", { name: foreign.headline })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Rome: 2 of 9 Macs load websites slowly." }).getAttribute("href")).toBe("/card/c3");
  await expectAccessible();
});

test("a card leads to its Macs", async () => {
  answers(() => aNow({ cards: [aCard(), aResult({ id: "c2", mac_ids: [5] })] }));
  show();
  expect((await screen.findByRole("link", { name: "View these 2 Macs" })).getAttribute("href")).toBe("/app/macs/?card=c1");
  expect(screen.getByRole("link", { name: "View this Mac" }).getAttribute("href")).toBe("/app/mac/?id=5");
});

test("a headline without a card leads to its Macs", async () => {
  const headline = "1 Mac has a weak Wi-Fi signal.";
  const showWith = async (macs_without_card: number[], cards = [aResult({ mac_ids: [] })]) => {
    answers(() => aNow({ headline, cards, macs_without_card }));
    const { unmount } = show();
    await screen.findByText(headline, { selector: "section p, h3" });
    const link = screen.queryByRole("link", { name: /^View (this|these)/ });
    unmount();
    return [link?.textContent, link?.getAttribute("href")];
  };
  expect(await showWith([5])).toEqual(["View this Mac", "/app/mac/?id=5"]);
  expect(await showWith([5, 6])).toEqual(["View these 2 Macs", "/app/macs/?state=problem"]);
  // The headline then speaks about the card, which has its own link.
  expect(await showWith([5], [aCard({ headline, mac_ids: [] })])).toEqual([undefined, undefined]);
});

test("whoever decides about the seats gets the sentence of the server and the way to the seats", async () => {
  const notice = "Example has 30 Macs, but only 25 seats. Add seats in Settings by January 10 to keep all Macs in the dashboard.";
  answers(() => aNow({ companies: [aCompany(), aCompany({ id: 2, name: "Muster", plan: { ...aCompany().plan, notice } })] }));
  show();
  expect((await screen.findByText(new RegExp(notice))).textContent).toBe(`${notice} View the seats of Muster`);
  expect(screen.getByRole("link", { name: "View the seats of Muster" }).getAttribute("href")).toBe("/app/settings/?company=2#seats");
  expect(screen.queryByRole("link", { name: "View the seats of Example" })).toBeNull();
  await expectAccessible();
});

test("the offices are listed with their problems", async () => {
  const offices = [
    { id: 2, name: "Munich", macs: 9, online: 0, problems: 0, is_offline: true },
    { id: 1, name: "Berlin", macs: 84, online: 72, problems: 12, is_offline: false },
  ];
  answers(() => aNow({ offices }));
  show();
  const table = within(await screen.findByRole("region", { name: "Offices" }));
  const rows = table.getAllByRole("row").slice(1);
  expect(rows.map((row) => [...row.children].map((cell) => cell.textContent))).toEqual([
    ["Munich", "0 of 9", "Offline"],
    ["Berlin", "72 of 84", "12"],
  ]);
  expect(table.getByRole("link", { name: "Berlin" }).getAttribute("href")).toBe("/app/macs/?q=Berlin");
  await expectAccessible();
});

test("the link of an office finds its Macs, also if the name contains a comma", async () => {
  for (const name of ["Berlin,Mitte", "Berlin, Mitte"]) {
    answers(() => aNow({ offices: [{ id: 1, name: `Example, ${name}`, macs: 9, online: 9, problems: 0, is_offline: false }] }));
    const { unmount } = show();
    const link = await screen.findByRole<HTMLAnchorElement>("link", { name: `Example, ${name}` });
    const words = new URL(link.href).searchParams.get("q")!;
    expect(words).toBe("Example Berlin Mitte");
    expect(matches(aMac({ place: name }), words)).toBe(true);
    unmount();
  }
});

test("without seats, the page explains why it does not show any Macs", async () => {
  const plan = { ...aCompany().plan, seats: 0, macs_used: 30 };
  let companies = [
    aCompany({
      plan: {
        ...plan,
        notice:
          "The Macs of Example are hidden in the dashboard because the company does not have any seats. Deriba continues to repair the connections of these Macs and to store their measurements. Buy seats in Settings to see the Macs again.",
      },
    }),
  ];
  answers(() =>
    aNow({ companies, mac_count: 0, note: "", headline: "Your Macs are hidden because your company does not have seats for them." }),
  );
  const { unmount } = show();
  expect((await screen.findByRole("link", { name: "View the seats of Example" })).getAttribute("href")).toBe("/app/settings/?company=1#seats");
  expect(screen.queryByRole("heading", { name: /^Add Macs/ })).toBeNull();
  await expectAccessible();
  unmount();
  companies = [aCompany({ may: [], plan })];
  show();
  const link = await screen.findByRole("link", { name: "View the owners" });
  expect(link.getAttribute("href")).toBe("/app/team/?company=1");
  expect(link.closest("p")!.textContent).toMatch(
    /^You cannot see the Macs of Example in the dashboard .* Ask an owner of Example to buy seats\. View the owners$/,
  );
});

test("a failed second attempt appears as a new alert", async () => {
  const second = later<unknown>();
  let isSecond = false;
  answers(() => (isSecond ? second.promise : refused(500, {})));
  show();
  const alert = await screen.findByRole("alert");
  isSecond = true;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(alert.isConnected).toBe(false);
  expect(screen.getAllByRole("status").some((status) => status.textContent === "Loading")).toBe(true);
  await act(async () => second.resolve(refused(500, {})));
  expect(screen.getByRole("alert").textContent).toBe(
    "Deriba could not load the latest data because the server reported an error. Try again in a minute.",
  );
});

test("only the latest result stands above the box", async () => {
  answers(() => aNow({ cards: [aResult({ text: "The latest result." }), aResult({ id: "c2", text: "An older result." })] }));
  show();
  const [latest, older] = await screen.findAllByRole("article");
  const box = screen.getByLabelText("Question or instruction");
  expect(latest!.textContent).toContain("The latest result.");
  expect(isBefore(latest!, box)).toBe(true);
  expect(isBefore(box, older!)).toBe(true);
  expect(within(older!).getByRole("button", { name: "Undo" })).toBeTruthy();
});

test("a screen reader hears the work and the result, and keeps its place", async () => {
  const headline = aCard().headline;
  let now = aNow({ headline, cards: [aCard(), aCard({ id: "c2", headline: "Rome: 2 of 9 Macs load websites slowly." })] });
  answers((_, sent) => {
    if (!sent) return now;
    const working = aCard({ state: "working", yes: null, no: null, text: "The repair is in progress on all 12 Macs." });
    now = { ...now, cards: [working, now.cards[1]!] };
    return working;
  });
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  const button = await screen.findByRole("button", { name: "Change the DNS server on 12 Macs" });
  const card = button.closest("article")!;
  const status = within(card).getAllByRole("status")[0]!;
  expect(status.textContent).toBe("");
  button.focus();
  await userEvent.keyboard("{Enter}");
  await waitFor(() => expect(status.textContent).toBe("The repair is in progress on all 12 Macs."));
  // The button has gone, and the browser would forget the place.
  await waitFor(() => expect(document.activeElement).toBe(card));

  // The next problem has the headline now, and the result stays where the person looks.
  now = aNow({
    headline: "Rome: 2 of 9 Macs load websites slowly.",
    cards: [now.cards[1]!, aResult({ id: "c3", text: "Another person approved this repair." }), aResult()],
  });
  await act(() => vi.advanceTimersByTimeAsync(5_000));
  expect(status.isConnected).toBe(true);
  expect(status.textContent).toBe("The internet connection is working again on all 12 Macs.");
  expect(screen.getAllByRole("article")[0]).toBe(card);
  expect(screen.getAllByRole("article")).toHaveLength(3);
  expect(card.getAttribute("aria-labelledby")).toBe(within(status).getByRole("heading").id);
  expect(document.activeElement).toBe(card);
  await expectAccessible();
});

test("after an undo, the repair is still there, and the open problem keeps the main button", async () => {
  const undone = aCard({
    id: "c2",
    state: "undone",
    headline: "Rome: 2 of 9 Macs load websites slowly.",
    text: "Deriba restored the previous settings.",
    yes: "Turn off IPv6 on 2 Macs",
    no: null,
  });
  answers(() => aNow({ headline: aCard().headline, cards: [aCard(), undone] }));
  show();
  expect(await screen.findByRole("button", { name: "Turn off IPv6 on 2 Macs" })).toBeTruthy();
  expect(mainButtons().map((button) => button.textContent)).toEqual(["Change the DNS server on 12 Macs"]);
});

test("the page mentions the Macs of an undone repair once", async () => {
  const undone = aCard({ state: "undone", text: "Deriba restored the previous settings.", no: null });
  answers(() => aNow({ headline: "2 Macs cannot reach websites.", cards: [undone], macs_without_card: [1, 2] }));
  show();
  await screen.findByText("Deriba restored the previous settings.");
  expect(screen.getAllByRole("link", { name: "View these 2 Macs" })).toHaveLength(1);
});

test("after a no, the heading has the focus, and the person can change their mind", async () => {
  let isDeclined = false;
  let othersHaveProblems = false;
  const postponed = {
    state: "declined",
    text: "If the problem still exists after December 28, 09:12, Deriba will ask about this repair again.",
    no: null,
    risk: "Internal servers may be unreachable during this time.",
  } as const;
  const { changes } = answers((_, sent) => {
    if (sent) {
      isDeclined = sent.reply === "no";
      return aCard({
        ...postponed,
        tip: "To stop all questions, automatic repairs and notifications in Berlin until Monday, enter this instruction on the Overview page: pause in Berlin until Monday",
      });
    }
    const headline = "12 Macs cannot reach websites.";
    return isDeclined
      ? aNow({ headline, later: [aCard(postponed)], macs_without_card: othersHaveProblems ? [1, 2, 3] : [1, 2] })
      : aNow({ headline: aCard().headline, cards: [aCard()] });
  });
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  (await screen.findByRole("button", { name: "Not now" })).focus();
  await userEvent.keyboard("{Enter}");
  const said = await screen.findByText(
    "To stop all questions, automatic repairs and notifications in Berlin until Monday, enter this instruction on the Overview page: pause in Berlin until Monday",
  );
  expect(said.getAttribute("role")).toBe("status");
  const card = screen.getByRole("article");
  expect(
    within(card).getByText("If the problem still exists after December 28, 09:12, Deriba will ask about this repair again."),
  ).toBeTruthy();
  expect(within(card).getByText("Internal servers may be unreachable during this time.")).toBeTruthy();
  // The card already describes these Macs.
  expect(screen.getAllByRole("link", { name: "View these 2 Macs" })).toHaveLength(1);
  othersHaveProblems = true;
  await act(() => vi.advanceTimersByTimeAsync(5_000));
  expect(screen.getByRole("link", { name: "View these 3 Macs" })).toBeTruthy();
  expect(document.activeElement).not.toBe(document.body);
  await expectAccessible();
  await userEvent.click(screen.getByRole("button", { name: "Change the DNS server on 12 Macs" }));
  expect(changes().map(([, path, body]) => [path, body.reply])).toEqual([
    ["/api/cards/c1/answer", "no"],
    ["/api/cards/c1/answer", "yes"],
  ]);
});

test("a card keeps its place while its Macs work", async () => {
  const rome = aCard({ id: "c2", headline: "Rome: 2 of 9 Macs load websites slowly.", yes: "Turn off IPv6 on 2 Macs" });
  const paris = aCard({ id: "c3", headline: "Paris: 3 of 12 Macs load websites slowly.", yes: "Turn off IPv6 on 3 Macs" });
  const offline = aCard({ kind: "offline", yes: null, no: null });
  let cards = [offline, rome, paris];
  answers((_, sent) => {
    if (!sent) return aNow({ headline: offline.headline, cards });
    const working = { ...rome, state: "working", yes: null, no: null, text: "The repair is in progress on both Macs." } as const;
    cards = [offline, working, paris];
    return working;
  });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Turn off IPv6 on 2 Macs" }));
  expect(await screen.findByText("The repair is in progress on both Macs.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Turn off IPv6 on 3 Macs" })).toBeTruthy();
});

test("a screen reader hears of a new problem, and not of each new number", async () => {
  const headlineWith = (macs: number) => `Berlin: ${macs} of 84 Macs cannot reach websites.`;
  let now = aNow({ headline: headlineWith(12), cards: [aCard({ headline: headlineWith(12) })] });
  answers(() => now);
  vi.useFakeTimers({ shouldAdvanceTime: true });
  show();
  await screen.findByRole("heading", { name: headlineWith(12) });
  const news = screen.getAllByRole("status").find((element) => element.classList.contains("only-for-screen-readers"))!;
  expect(news.textContent).toBe(headlineWith(12));
  now = aNow({ headline: headlineWith(13), cards: [aCard({ headline: headlineWith(13) })] });
  await act(() => vi.advanceTimersByTimeAsync(5_000));
  expect(screen.getByRole("heading", { name: headlineWith(13) })).toBeTruthy();
  expect(news.textContent).toBe(headlineWith(12));
  now = aNow();
  await act(() => vi.advanceTimersByTimeAsync(5_000));
  expect(news.textContent).toBe("Deriba did not detect any problems.");
});

test("a viewer sees whom to ask, and no button that the server would refuse", async () => {
  const askWhom = "Only the help desk, administrators and owners can start or undo repairs. Ask Jonas or Tom.";
  const question = aCard({
    id: "c2",
    kind: "alone",
    headline: "May Deriba change the DNS server in Berlin automatically in the future?",
    yes: null,
    no: null,
    ask_whom: "Only administrators and owners can change the rules of the company.",
  });
  answers(() =>
    aNow({
      companies: [aCompany({ may: [] })],
      headline: aCard().headline,
      cards: [aCard({ yes: null, no: null, ask_whom: askWhom }), question],
    }),
  );
  show();
  await screen.findByText(askWhom);
  expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Sign out"]);
  expect(screen.queryByText(question.headline)).toBeNull();
  expect(screen.getByRole("link", { name: "View the administrators" }).getAttribute("href")).toBe("/app/team/");
  await expectAccessible();
});

test("each time stands on the clock of its company", async () => {
  const companies = [aCompany(), aCompany({ id: 2, name: "Kiwi", zone: "Pacific/Auckland" })];
  const repaired = [
    { company_id: 1, at: "2026-12-27T09:12:00Z", day: "2026-12-27", text: "Example: Deriba restarted Wi-Fi on Tom's Mac." },
    { company_id: 2, at: "2026-12-27T09:12:00Z", day: "2026-12-27", text: "Kiwi: Deriba restarted Wi-Fi on Ann's Mac." },
  ];
  answers(() => aNow({ companies, repaired }));
  show();
  await screen.findByRole("heading", { name: "Automatic repairs today" });
  expect(screen.getAllByRole("time").map((time) => time.textContent)).toEqual(["10:12", "22:12"]);
  const zones = "The times on this page refer to the time zones of your companies, Europe/Berlin and Pacific/Auckland.";
  expect(screen.getByText(zones)).toBeTruthy();
});

test("two presses of Enter start one company", async () => {
  const created = later<unknown>();
  let companies = [] as ReturnType<typeof aCompany>[];
  const { changes } = answers((path) => {
    if (path.startsWith("/api/companies")) return created.promise;
    if (path.startsWith("/api/settings")) return theSettings();
    return aNow({ companies, headline: "Add your first Mac.", note: "", mac_count: 0 });
  });
  show();
  await userEvent.type(await screen.findByLabelText("Company name"), "Acme{Enter}{Enter}");
  expect(screen.getByText(/If your company already uses Deriba, ask an administrator to invite/)).toBeTruthy();
  expect(changes()).toHaveLength(1);
  expect(changes()[0]![1]).toContain("/api/companies?name=Acme&time_zone=");
  await expectAccessible();
  companies = [aCompany()];
  await act(async () => created.resolve({ id: 1 }));
  expect(await screen.findByRole("heading", { name: "Add Macs to Example" })).toBeTruthy();
  expect(mainButtons().map((button) => button.textContent)).toEqual(["Copy link"]);
  await expectAccessible();
});

test("somebody without the permission to add Macs learns whom to ask", async () => {
  const companies = [aCompany({ may: ["repair", "ask"] })];
  const { asked } = answers(() => aNow({ companies, headline: "Your company has not added any Macs yet.", note: "", mac_count: 0 }));
  show();
  const link = await screen.findByRole("link", { name: "View the administrators" });
  expect(link.getAttribute("href")).toBe("/app/team/?company=1");
  expect(link.closest("p")!.textContent).toMatch(
    /^Before you can see problems and repairs on this page, an administrator has to add the first Mac of Example\./,
  );
  // The server would refuse to send the link for new Macs.
  expect(asked.mock.calls.map(([path]) => path)).toEqual(["/api/now"]);
  expect(screen.queryByRole("alert")).toBeNull();
  await expectAccessible();
});

test("the page shows the refusal of the server if the permission to add Macs has just ended", async () => {
  answers((path) =>
    path.startsWith("/api/settings")
      ? refused(403, { detail: "Only administrators and owners can change the rules of the company. Ask Tom." })
      : aNow({ headline: "Add your first Mac.", mac_count: 0 }),
  );
  show();
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Only administrators and owners can change the rules of the company. Ask Tom.",
  );
  expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
});

test("the link of one company never stands below the name of another", async () => {
  answers((path) => {
    if (path === "/api/now") return aNow({ companies: twoCompanies, mac_count: 0 });
    const id = Number(new URL(path, "http://localhost").searchParams.get("company_id"));
    return theSettings({
      company: { id, name: `Company ${id}`, level: "ask", time_zone: "UTC" },
      join: { link: `https://example.com/join/${id}`, command: "" },
      has_package: id === 1,
    });
  });
  show();
  await screen.findByRole("heading", { name: "Add Macs to Company 1" });
  expect(screen.getByRole("link", { name: "Download package" }).getAttribute("href")).toBe("/downloads/Deriba.pkg");
  await userEvent.selectOptions(screen.getByLabelText("Company"), "2");
  await screen.findByRole("heading", { name: "Add Macs to Company 2" });
  expect(screen.getByText("https://example.com/join/2")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Download profile" }).getAttribute("href")).toBe("/api/profile?company_id=2");
  expect(screen.queryByRole("link", { name: "Download package" })).toBeNull();
});

test("only one click joins a company, and it shows who invites", async () => {
  const joined = later<unknown>();
  const { changes } = answers((path) =>
    path === "/api/now" ? aNow({ companies: [], invitations: [{ id: 7, company: "Muster", inviter: "eve@example.com" }] }) : joined.promise,
  );
  show();
  await screen.findByRole("heading", { name: "eve@example.com invited you to join Muster." });
  expect(screen.queryByText(/If your company already uses Deriba/)).toBeNull();
  expect(changes()).toEqual([]);
  await expectAccessible();
  await userEvent.dblClick(screen.getByRole("button", { name: "Join Muster" }));
  expect(changes()).toEqual([["POST", "/api/invitations/7/answer", { reply: "yes" }]]);
  await act(async () => joined.resolve({ ok: true }));
  expect(screen.queryByRole("alert")).toBeNull();
});
