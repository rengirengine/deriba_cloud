"use client";

import { type FormEvent, useState } from "react";
import { AddFirstMacs } from "./AddMacs";
import { type Card, type Company, type Now, type Permission, post } from "./api";
import { Box } from "./Box";
import { CardView, isQuestion } from "./CardView";
import { Invitations } from "./Invitations";
import { Problem, Result, Waiting, ZoneNote } from "./parts";
import { clock, dayName } from "./times";
import { useClick } from "./useClick";
import { useOutcome } from "./useOutcome";
import { usePolled } from "./usePolled";
import { useTitle } from "./useTitle";

const WELCOME = "Set up Deriba for your company";

/** The first page: open problems, questions, the text field for questions, offices and recent repairs. */
export function NowPage() {
  const { document: now, problem, read } = usePolled<Now>("/now", 5);
  const [outcome, setOutcome] = useOutcome();
  const [answeredId, setAnsweredId] = useState("");
  useTitle(!now ? "Overview" : now.companies.length === 0 ? WELCOME : now.headline);

  function answered(card: Card) {
    // The page still shows a declined card with its date, but without its tip.
    setOutcome({ text: card.state === "declined" ? (card.tip ?? "") : "", isProblem: false });
    setAnsweredId(card.id);
    return read();
  }

  if (!now)
    return (
      <>
        <h1>Overview</h1>
        <Waiting problem={problem} onTryAgain={read} />
        <News key="news" />
      </>
    );
  if (now.companies.length === 0) return <Start invitations={now.invitations} onChange={read} />;

  const { problems, waiting, question, older } = arranged(now, answeredId);
  const canRepair = problems.some((card) => card.yes && isOpen(card));
  const zoneOf = (id: number) => now.companies.find((company) => company.id === id)?.zone ?? "UTC";
  const askable = having(now.companies, "ask");
  const hasProblem = now.cards.some((card) => !isQuestion(card) && isOpen(card));
  const undone = now.cards.filter((card) => card.state === "undone" && card.yes);
  const postponed = new Set([...now.later, ...undone].flatMap((card) => card.mac_ids));
  const isDescribed = hasProblem || (postponed.size > 0 && now.macs_without_card.every((id) => postponed.has(id)));
  return (
    <>
      <header>
        <h1 tabIndex={-1}>Overview</h1>
        {now.note && <p className="secondary">{now.note}</p>}
      </header>
      <Result outcome={problem ? { text: problem, isProblem: true } : outcome} />
      <PlanNotices companies={now.companies} isEmpty={now.mac_count === 0} />
      {now.mac_count === 0 && !now.companies.some(isHidden) && <AddFirstMacs companies={now.companies} />}
      <div className="columns">
        <div className="flow">
          {now.mac_count > 0 && (
            <section className="flow" aria-labelledby="problems">
              <h2 id="problems">Problems</h2>
              {!isDescribed && <WithoutCard now={now} />}
              {problems.map((card) => (
                <CardView key={card.id} card={card} heading="h3" isMain={isOpen(card)} onAnswer={answered} />
              ))}
              {now.later.map((card) => (
                <CardView key={card.id} card={card} heading="h3" isMain={false} onAnswer={answered} />
              ))}
              {waiting.length > 0 && (
                <>
                  <h3 id="waiting">Other problems</h3>
                  <ul className="lines" aria-labelledby="waiting">
                    {waiting.map((card) => (
                      <li key={card.id}>
                        <a href={`/card/${card.id}`}>{card.headline}</a>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </section>
          )}
          {now.mac_count > 0 && askable.length > 0 && <Box companies={askable} isMain={!canRepair && !question} onAnswer={read} />}
          {question && <CardView key={question.id} card={question} heading="h2" isMain={!canRepair} onAnswer={answered} />}
          <Invitations invitations={now.invitations} isMain={false} onAnswer={read} />
          {older.map((card) => (
            <CardView key={card.id} card={card} heading="h2" isMain={false} onAnswer={answered} />
          ))}
          {now.companies.every((company) => company.may.length === 0) && (
            <p>
              As a viewer, you can see all problems and repairs. To approve repairs or ask questions, request the role Help desk from an
              administrator. <a href="/app/team/">View the administrators</a>
            </p>
          )}
        </div>
        <div className="flow">
          {now.offices.length > 0 && <Offices offices={now.offices} />}
          {now.repaired.length > 0 && (
            <section className="flow" aria-labelledby="repaired">
              <h2 id="repaired">Automatic repairs today</h2>
              <ul className="lines">
                {now.repaired.map((line, index) => {
                  const zone = zoneOf(line.company_id);
                  return (
                    <li key={index}>
                      <time dateTime={line.at ?? line.day}>{line.at ? clock(line.at, zone) : dayName(line.day, zone)}</time>
                      <span>{line.text}</span>
                    </li>
                  );
                })}
              </ul>
              <ZoneNote zones={now.repaired.filter((line) => line.at).map((line) => zoneOf(line.company_id))} />
            </section>
          )}
        </div>
      </div>
      <News key="news" now={now} />
    </>
  );
}

const having = (companies: Company[], permission: Permission) => companies.filter((company) => company.may.includes(permission));
const isOpen = (card: Card) => card.state === "open" || card.state === "working";
/** Without seats, the dashboard hides all Macs of the company. */
const isHidden = ({ plan }: Company) => plan.seats === 0 && plan.macs_used > 0;

/** The page shows the first problem, the first one that this person can solve, and the latest result. All other
 * problems are links. Questions that this person cannot answer are omitted. The card that this person answered
 * stays on the page, and its result comes first. */
function arranged(now: Now, answeredId: string) {
  const all = now.cards.filter((card) => !isQuestion(card));
  const open = all.filter(isOpen);
  const results = all.filter((card) => !isOpen(card));
  const asking = open.findIndex((card) => card.yes);
  const isShown = (card: Card, index: number) => index === 0 || index === asking || card.id === answeredId;
  const own = results.find((card) => card.id === answeredId);
  const result = own ?? results[0];
  return {
    problems: [...(own ? [own] : []), ...open.filter(isShown), ...(result && !own ? [result] : [])],
    waiting: open.filter((card, index) => !isShown(card, index)),
    question: now.cards.find((card) => isQuestion(card) && card.yes),
    older: results.filter((card) => card !== result),
  };
}

/** The state of the Macs if no card describes it. */
function WithoutCard({ now }: { now: Now }) {
  const macs = now.macs_without_card;
  return (
    <p>
      {now.headline}{" "}
      {macs.length === 1 ? (
        <a href={`/app/mac/?id=${macs[0]}`}>View this Mac</a>
      ) : (
        macs.length > 1 && <a href="/app/macs/?state=problem">View these {macs.length} Macs</a>
      )}
    </p>
  );
}

function PlanNotices({ companies, isEmpty }: { companies: Company[]; isEmpty: boolean }) {
  return companies.map((company) => {
    const { id, name, plan } = company;
    if (plan.notice)
      return (
        <p key={id} className="notice">
          {plan.notice} <a href={`/app/settings/?company=${id}#seats`}>View the seats of {name}</a>
        </p>
      );
    if (!isEmpty || !isHidden(company)) return null;
    return (
      <p key={id} className="notice">
        You cannot see the Macs of {name} in the dashboard because the company does not have any seats. Deriba continues to repair the
        connections of these Macs and to store their measurements. Ask an owner of {name} to buy seats.{" "}
        <a href={`/app/team/?company=${id}`}>View the owners</a>
      </p>
    );
  });
}

function Offices({ offices }: { offices: Now["offices"] }) {
  return (
    <section className="flow" aria-labelledby="offices">
      <h2 id="offices">Offices</h2>
      <table>
        <thead>
          <tr>
            <th scope="col">Office</th>
            <th scope="col" className="number">
              Online
            </th>
            <th scope="col" className="number">
              Problems
            </th>
          </tr>
        </thead>
        <tbody>
          {offices.map(({ id, name, macs, online, problems, is_offline }) => (
            <tr key={id}>
              <th scope="row">
                <a href={`/app/macs/?q=${encodeURIComponent(name.replaceAll(/,\s*/g, " "))}`}>{name}</a>
              </th>
              <td className="number">
                {online} of {macs}
              </td>
              <td className={is_offline || problems > 0 ? "number problem" : "number"}>{is_offline ? "Offline" : problems}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

/** Announces to screen readers when a problem begins or ends. It ignores changes of the numbers in the headline. */
function News({ now }: { now?: Now }) {
  const problems = now?.cards
    .filter((card) => !isQuestion(card) && isOpen(card))
    .map((card) => card.id)
    .join();
  const [told, setTold] = useState({ problems, text: "" });
  if (told.problems !== problems) setTold({ problems, text: now?.headline ?? "" });
  return (
    <p role="status" className="only-for-screen-readers">
      {told.text}
    </p>
  );
}

function Start({ invitations, onChange }: { invitations: Now["invitations"]; onChange: () => unknown }) {
  const { isSending, problem, click } = useClick();
  const [name, setName] = useState("");

  function create(event: FormEvent) {
    event.preventDefault();
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    void click(async () => {
      await post(`/companies?name=${encodeURIComponent(name)}&time_zone=${encodeURIComponent(zone)}`);
      await onChange();
    });
  }

  return (
    <>
      <h1 tabIndex={-1}>{WELCOME}</h1>
      <Invitations invitations={invitations} isMain onAnswer={onChange} />
      <form className="flow" onSubmit={create}>
        <p>
          After you have entered the name of your company, you can add its Macs to this dashboard.
          {invitations.length === 0 &&
            " If your company already uses Deriba, ask an administrator to invite the e-mail address with which you signed in."}
        </p>
        <label className="field">
          Company name
          <input maxLength={100} required autoComplete="organization" value={name} onChange={(event) => setName(event.target.value)} />
        </label>
        {problem && <Problem>{problem}</Problem>}
        <button type="submit" className={invitations.length > 0 ? "button" : "button main"} aria-disabled={isSending}>
          Create company
        </button>
      </form>
    </>
  );
}
