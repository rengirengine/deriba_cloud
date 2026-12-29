import { type FormEvent, useId, useState } from "react";
import type { Settings } from "./api";
import { Choice } from "./Field";
import { Problem, Status } from "./parts";
import { useClick } from "./useClick";

type Tasks = Settings["agent_tasks"];

const TASKS: { value: Tasks; label: string }[] = [
  { value: "never", label: "Prohibit tasks" },
  { value: "look", label: "Allow tasks in which Claude Code and Codex read files and suggest changes" },
  { value: "change", label: "Also allow changes to files in the folder after an administrator has approved the exact change" },
];

export const SAVED_IN_PROFILE = "The setting was saved. Download the new profile and upload it to your device management.";

interface AgentsProps {
  tasks: Tasks;
  folder: string;
  onSave: (tasks: Tasks, folder: string) => Promise<unknown>;
}

/** The permissions of Claude Code and Codex in the configuration profile. Changes require a new download of the profile. */
export function AgentsInProfile({ tasks, folder, onSave }: AgentsProps) {
  const { isSending, isDone, problem, click } = useClick();
  // Undefined until the person changes a value, so that changes by other administrators appear.
  const [chosen, setChosen] = useState<Tasks>();
  const [typed, setTyped] = useState<string>();
  const hint = useId();
  const level = chosen ?? tasks;
  const path = typed ?? folder;
  const wanted = level === "never" ? "" : path.trim();
  const isSame = level === tasks && wanted === folder;

  function save(event: FormEvent) {
    event.preventDefault();
    if (isSame) return;
    void click(async () => {
      await onSave(level, wanted);
      setChosen(undefined);
      setTyped(undefined);
    });
  }

  return (
    <form className="flow" onSubmit={save}>
      <h3>Tasks for Claude Code and Codex</h3>
      <p>
        On the page of a Mac, administrators can send tasks to Claude Code and Codex, two programs that examine and change files. The
        permission for these tasks is part of the configuration profile and applies to all Macs on which you install the profile.
      </p>
      <Choice
        legend="Tasks for Claude Code and Codex on Macs with this profile"
        hidesLegend
        options={TASKS}
        value={level}
        onChange={setChosen}
      />
      {level !== "never" && (
        <>
          <p>
            Deriba does not ask the users of these Macs for permission. They receive a notification when a task starts and can prohibit
            further tasks by entering <code>deriba agents forbid</code> in Terminal.
          </p>
          <label className="field">
            Folder
            <input
              autoComplete="off"
              required={level === "change"}
              aria-describedby={hint}
              value={path}
              onChange={(event) => setTyped(event.target.value)}
            />
          </label>
          <p id={hint} className="secondary">
            Enter the folder for the tasks, such as ~/Projects. Claude Code can read the files in this folder, whereas Codex can read all
            files of the user. Without a folder, Claude Code can read only the measurements of Deriba, while Codex does not accept tasks.
          </p>
        </>
      )}
      {problem && <Problem>{problem}</Problem>}
      <div className="buttons">
        <button type="submit" className="button" aria-label="Save the setting for tasks" aria-disabled={isSending || isSame}>
          Save
        </button>
        <Status>{isDone && isSame && SAVED_IN_PROFILE}</Status>
      </div>
    </form>
  );
}
