import { useEffect, useRef, useState } from "react";
import { type Answer, type Card, type Company, type Permission, post } from "./api";
import { CardView, useCard } from "./CardView";
import { CompanyChoice } from "./CompanyChoice";
import { CopyButton, Problem } from "./parts";
import { useClick } from "./useClick";

const EXAMPLES: { text: string; needs: Permission }[] = [
  { text: "Why was Anna's connection interrupted at 3 pm?", needs: "ask" },
  { text: "Pause repairs in Berlin until Monday", needs: "rules" },
  { text: "Report about the last outage for our internet provider", needs: "ask" },
];

/** After this time, the page mentions that an answer can take a minute. */
const LONG_SECONDS = 10;

interface BoxProps {
  /** The companies about which this person can ask questions. */
  companies: Company[];
  /** Whether this form can have the main button of the page. */
  isMain: boolean;
  onAnswer: () => unknown;
}

/** A text field for questions, complaints and instructions. */
export function Box({ companies, isMain, onAnswer }: BoxProps) {
  const [text, setText] = useState("");
  const [selected, setSelected] = useState(companies[0]!.id);
  // The person can lose access to the selected company while the page is open.
  const company = companies.find(({ id }) => id === selected) ?? companies[0]!;
  const mayInstruct = company.may.includes("rules");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Answer>();
  const [isLong, setLong] = useState(false);
  const { isSending, problem, click } = useClick();
  const request = useRef<AbortController>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const place = useRef<HTMLDivElement>(null);
  const isCardMain = isMain && Boolean(answer?.card?.yes);

  // On phones, the answer can appear below the visible area.
  useEffect(() => {
    if (question) place.current?.scrollIntoView({ block: "nearest" });
  }, [question, answer?.text]);

  useEffect(() => {
    if (!isSending) return;
    const timer = setTimeout(() => setLong(true), LONG_SECONDS * 1000);
    return () => clearTimeout(timer);
  }, [isSending]);

  function ask(words: string, company_id: number, mac_id: number | null = null) {
    if (!words.trim()) return;
    void click(async () => {
      request.current = new AbortController();
      setAnswer(undefined);
      setQuestion(words);
      setLong(false);
      // Keep a new text that the person has already started.
      setText((typed) => (typed === words ? "" : typed));
      const giveBack = () => setText((typed) => typed || words);
      try {
        const found = await post<Answer>("/ask", { text: words, mac_id, company_id }, { signal: request.current.signal });
        setAnswer(found);
        // The person can edit the question if the choices do not contain the right Mac.
        if (found.choices.length > 0) giveBack();
        await onAnswer();
      } catch (refused) {
        setQuestion("");
        giveBack();
        throw refused;
      }
    });
  }

  const takeBack = ({ company_id, rule_ids }: Answer) =>
    click(async () => {
      const done = "Deriba no longer follows your last instruction.";
      await post("/settings", { company_id, withdraw_rules: rule_ids }, { done });
      setAnswer({ text: done, copy: "", choices: [], card: null, rule_ids: [], company_id });
      await onAnswer();
    });

  return (
    <section aria-labelledby="ask" className="flow">
      <h2 id="ask">Ask Deriba</h2>
      <CompanyChoice
        companies={companies}
        value={company.id}
        onChange={(id) => {
          setSelected(id);
          // Remove the answer about the previous company. A pending request keeps its question.
          if (isSending) return;
          setQuestion("");
          setAnswer(undefined);
        }}
      />
      <form
        className="flow"
        onSubmit={(event) => {
          event.preventDefault();
          ask(text, company.id);
        }}
      >
        <label className="field">
          {mayInstruct ? "Question or instruction" : "Question"}
          <textarea
            ref={input}
            rows={2}
            maxLength={2000}
            required
            value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                ask(text, company.id);
              }
            }}
          />
        </label>
        <button type="submit" className={isMain && !isCardMain ? "button main" : "button"} aria-disabled={isSending}>
          Send
        </button>
      </form>
      {!text && !question && (
        <div>
          <p className="secondary" id="examples">
            Examples
          </p>
          <ul aria-labelledby="examples">
            {EXAMPLES.filter(({ needs }) => company.may.includes(needs)).map((example) => (
              <li key={example.text}>
                <button
                  type="button"
                  className="link"
                  onClick={() => {
                    setText(example.text);
                    input.current?.focus();
                  }}
                >
                  {example.text}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div ref={place} className="flow">
        {question && <p className="secondary">You wrote: {question}</p>}
        <div role="status">
          {answer ? (
            <p className="as-written">{answer.text}</p>
          ) : (
            isSending && <p>Deriba is examining the measurements of your Macs. {isLong && "The answer can take up to a minute."}</p>
          )}
        </div>
        {isSending && !answer && isLong && (
          <button type="button" className="button" onClick={() => request.current?.abort()}>
            Cancel
          </button>
        )}
        {problem && <Problem>{problem}</Problem>}
        {answer && (answer.choices.length > 0 || answer.copy || answer.rule_ids.length > 0) && (
          <div className="buttons">
            {answer.choices.map((choice) => (
              <button
                key={choice.mac_id ?? choice.text}
                type="button"
                className="button"
                onClick={() => ask(choice.text, answer.company_id, choice.mac_id)}
              >
                {choice.label}
              </button>
            ))}
            {answer.copy && <CopyButton label="Copy message" text={answer.copy} />}
            {answer.rule_ids.length > 0 && (
              <button type="button" className="button" aria-disabled={isSending} onClick={() => takeBack(answer)}>
                Undo
              </button>
            )}
          </div>
        )}
        {answer?.card && <CardOfAnswer card={answer.card} isMain={isCardMain} onAnswer={onAnswer} />}
      </div>
    </section>
  );
}

/** Reads the card separately, because the overview removes it some time after the repair. */
function CardOfAnswer({ card, isMain, onAnswer }: { card: Card; isMain: boolean; onAnswer: () => unknown }) {
  const { document, put } = useCard(card.id);
  return (
    <CardView
      card={document ?? card}
      heading="h3"
      isMain={isMain}
      onAnswer={(answered) => {
        put(answered);
        return onAnswer();
      }}
    />
  );
}
