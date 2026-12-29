"use client";

import { CardView, isFinished, isQuestion, useCard } from "./CardView";
import { Result, Waiting } from "./parts";
import { useAddress } from "./useAddress";
import { useOutcome } from "./useOutcome";
import { useTitle } from "./useTitle";

/** The page behind the links in Slack, Teams and e-mails. */
export function CardPage() {
  const id = useAddress()?.pathname.split("/")[2];
  const { document: card, problem, isMissing, read, put } = useCard(id);
  const [outcome, setOutcome] = useOutcome();
  useTitle(!card ? "Problem" : isFinished(card) ? `${isQuestion(card) ? "Answered" : "Repaired"}: ${card.headline}` : card.headline);

  if (!card)
    return (
      <>
        <h1>Problem</h1>
        <Waiting problem={problem} onTryAgain={isMissing ? undefined : read} />
        {isMissing && (
          <p>
            <a href="/app/">Go to Overview</a>
          </p>
        )}
      </>
    );
  return (
    <>
      <Result outcome={problem ? { text: problem, isProblem: true } : outcome} />
      <CardView
        card={card}
        heading="h1"
        isMain
        onAnswer={(answered) => {
          setOutcome({ text: "", isProblem: false });
          put(answered);
        }}
      />
      <p>
        <a href="/app/">Go to Overview</a>
      </p>
    </>
  );
}
