import { type FormEvent, useId, useState } from "react";
import { type Card, post } from "./api";
import { CopyButton, Problem } from "./parts";
import { useClick } from "./useClick";
import { usePolled } from "./usePolled";

/** Cards that ask for a decision and do not report a problem. */
export const isQuestion = (card: Card) => ["name_place", "alone", "new_macs"].includes(card.kind);

/** After a completed repair, the text contains the result and replaces the headline. */
export const isFinished = (card: Card) => card.state === "done" && card.text !== "";

interface CardViewProps {
  card: Card;
  heading: "h1" | "h2" | "h3";
  /** Whether the first button of the card can be the main button of the page. */
  isMain: boolean;
  onAnswer: (card: Card) => unknown;
}

export const useCard = (id: string | undefined) => usePolled<Card>(id && `/cards/${id}`, (card) => (card?.state === "working" ? 2 : 15));

/** The status of the page after an answer. A declined card leaves its place, and all other cards contain their result. */
export const resultOf = (card: Card) => ({
  text: card.state === "declined" ? [card.text, card.tip].filter(Boolean).join(" ") : "",
  isProblem: false,
});

/** One problem or question with its buttons. The server provides the texts. */
export function CardView({ card, heading: Heading, isMain, onAnswer }: CardViewProps) {
  const { isSending, problem, click } = useClick();
  const [name, setName] = useState("");
  const id = useId();
  const isDone = isFinished(card);
  const title = (
    <Heading id={id} tabIndex={-1}>
      {isDone ? card.text : card.headline}
    </Heading>
  );

  const answer = (reply: "yes" | "no" | "undo") =>
    click(async () => await onAnswer(await post<Card>(`/cards/${card.id}/answer`, { reply, text: name })));

  function submit(event: FormEvent) {
    event.preventDefault();
    void answer("yes");
  }

  const isNext = isMain && card.yes !== null;
  return (
    <article className={`flow card ${isNext ? "next" : ""}`} aria-busy={isSending} aria-labelledby={id}>
      {!isDone && title}
      {/* The element stays the same from the click to the result, because screen readers announce only changes. */}
      <div role="status">{isDone ? title : card.state !== "open" && card.text && <p>{card.text}</p>}</div>
      {card.state === "open" && card.text && <p>{card.text}</p>}
      {card.risk && <p>{card.risk}</p>}
      {isDone && (
        <p className="secondary">
          {card.headline} {card.answered_by && `${card.answered_by} ${isQuestion(card) ? "answered this question" : "approved the repair"}.`}
        </p>
      )}
      {(card.yes || card.no || card.undo || card.copy) && (
        <form onSubmit={submit} className="buttons">
          {card.asks_name && card.yes && (
            <label className="field">
              Office name
              <input maxLength={60} required autoComplete="off" value={name} onChange={(event) => setName(event.target.value)} />
            </label>
          )}
          {card.yes && (
            <button type="submit" className={isNext ? "button main" : "button"} aria-disabled={isSending}>
              {card.yes}
            </button>
          )}
          {card.no && (
            <button type="button" className="button" aria-disabled={isSending} onClick={() => answer("no")}>
              {card.no}
            </button>
          )}
          {card.undo && (
            <button type="button" className="button" aria-disabled={isSending} onClick={() => answer("undo")}>
              {card.undo}
            </button>
          )}
          {card.copy && <CopyButton label={card.copy.label} text={card.copy.text} />}
        </form>
      )}
      {problem && <Problem>{problem}</Problem>}
      {card.ask_whom && <p>{card.ask_whom}</p>}
      {card.tip && <p className="secondary">{card.tip}</p>}
      {(card.mac_ids.length > 0 || card.why.length > 0) && (
        <div className="more">
          {card.mac_ids.length === 1 && <a href={`/app/mac/?id=${card.mac_ids[0]}`}>View this Mac</a>}
          {card.mac_ids.length > 1 && <a href={`/app/macs/?card=${card.id}`}>View these {card.mac_ids.length} Macs</a>}
          {card.why.length > 0 && (
            <details>
              <summary>Technical details</summary>
              {card.why.map((reason) => (
                <p key={reason}>{reason}</p>
              ))}
            </details>
          )}
        </div>
      )}
    </article>
  );
}
