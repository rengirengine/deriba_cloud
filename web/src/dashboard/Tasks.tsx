import { type FormEvent, useState } from "react";
import { type Agent, type OneMac, post, type Task } from "./api";
import { Confirmed } from "./DialogButton";
import { Problem, Section } from "./parts";
import { dayAndClock } from "./times";
import { useClick } from "./useClick";

const NAMES: Record<Agent, string> = { claude: "Claude Code", codex: "Codex" };

/** The limit of the server. */
const LONGEST_TEXT = 4000;

interface TasksProps {
  mac: OneMac;
  onChange: () => Promise<void>;
}

/** Tasks for Claude Code or Codex on this Mac. Changes require the approval of a proposal. */
export function Tasks({ mac, onChange }: TasksProps) {
  const isAllowed = mac.may.includes("tasks");
  if (!isAllowed && mac.tasks.length === 0) return null;
  return (
    <Section title="Tasks for Claude Code and Codex">
      {isAllowed ? (
        <>
          <p>
            Claude Code and Codex are programs that can examine files on this Mac and propose changes, using the Anthropic or OpenAI account
            with which they are signed in.
          </p>
          <NewTask mac={mac} onChange={onChange} />
        </>
      ) : (
        <p>Only administrators and owners can read the texts of these tasks and the answers of Claude Code and Codex.</p>
      )}
      {mac.tasks.map((task) => (
        <OneTask key={task.id} mac={mac} task={task} onChange={onChange} />
      ))}
    </Section>
  );
}

function NewTask({ mac, onChange }: TasksProps) {
  const { isSending, problem, click } = useClick();
  const [chosen, setChosen] = useState<Agent>();
  const [text, setText] = useState("");
  const { agents } = mac;

  if (!agents)
    return (
      <p>
        Deriba does not accept tasks for this Mac yet. If you installed Deriba with the configuration profile of your company, allow tasks
        in Settings, under Add Macs, and upload the new profile to your device management. Otherwise, the user of the Mac has to enter{" "}
        <code>deriba agents allow</code> in Terminal.
      </p>
    );
  if (!agents.is_ready)
    return (
      <p>
        Deriba cannot start tasks at the moment, because the Mac is asleep, nobody is signed in to macOS, or somebody has prohibited tasks.
      </p>
    );
  const agent = chosen && agents.names.includes(chosen) ? chosen : agents.names[0];
  if (!agent)
    return (
      <p>
        Deriba did not find either of these programs on the Mac. As soon as one of them is installed, the user of the Mac has to enter{" "}
        <code>deriba agents allow</code> in Terminal again, unless the configuration profile of your company allows tasks.
      </p>
    );

  function send(event: FormEvent) {
    event.preventDefault();
    void click(async () => {
      await post<Task>(`/macs/${mac.id}/tasks`, { agent, text: text.trim() });
      setText("");
      await onChange();
    });
  }

  return (
    <form className="flow" onSubmit={send}>
      {agents.names.length > 1 && (
        <fieldset className="choices">
          <legend>Program</legend>
          {agents.names.map((name) => (
            <label key={name}>
              <input type="radio" name="agent" checked={name === agent} onChange={() => setChosen(name)} />
              <span>{NAMES[name]}</span>
            </label>
          ))}
        </fieldset>
      )}
      <label className="field">
        Task for {NAMES[agent]}
        <textarea rows={3} maxLength={LONGEST_TEXT} required value={text} onChange={(event) => setText(event.target.value)} />
      </label>
      <p className="secondary">
        {agents.level === "look"
          ? `${NAMES[agent]} can read the permitted files, but it cannot change them.`
          : `If the task requires a change to a file, ${NAMES[agent]} describes the change and waits for your approval.`}{" "}
        The user of the Mac receives a notification when the task starts. Deriba stops tasks after 10 minutes and deletes them with their
        answers after 30 days.
      </p>
      {problem && <Problem>{problem}</Problem>}
      <div className="buttons">
        <button type="submit" className="button" aria-disabled={isSending}>
          Send task
        </button>
      </div>
    </form>
  );
}

function OneTask({ mac, task, onChange }: { mac: OneMac; task: Task; onChange: () => Promise<void> }) {
  const { isSending, problem, click } = useClick();
  const person = task.asked_by || "Somebody with a deleted account";
  return (
    <article className="card flow" aria-labelledby={`task-${task.id}`}>
      <h3 id={`task-${task.id}`}>{task.level === "change" ? "Approved proposal" : `Task for ${task.agent_name}`}</h3>
      <p className="secondary">
        {task.level === "change"
          ? `${person} approved this proposal of ${task.agent_name}`
          : `${person} sent this task to ${task.agent_name}`}{" "}
        ({dayAndClock(task.asked_at, mac.zone)}).
      </p>
      {task.text && <p className="as-written">{task.text}</p>}
      <p role="status">{task.state_text}</p>
      {task.answer && <p className="as-written">{task.answer}</p>}
      {task.proposal && (
        <>
          <h4>Proposal</h4>
          <p className="as-written">{task.proposal}</p>
        </>
      )}
      {problem && <Problem>{problem}</Problem>}
      <div className="buttons">
        {task.can_approve && (
          <Confirmed
            label="Approve proposal"
            className="button"
            title={`Allow ${task.agent_name} to change files on ${mac.name}?`}
            yes="Approve"
            onYes={async () => {
              await post<Task>(`/tasks/${task.id}/approve`);
              await onChange();
            }}
          >
            {task.agent_name} will change files in the permitted folder as described in the proposal. Read the proposal completely before
            you approve it, because Deriba cannot undo the changes.
          </Confirmed>
        )}
        {task.can_stop && (
          <button
            type="button"
            className="button"
            aria-disabled={isSending}
            onClick={() =>
              click(async () => {
                await post(`/tasks/${task.id}/stop`);
                await onChange();
              })
            }
          >
            Stop task
          </button>
        )}
      </div>
    </article>
  );
}
