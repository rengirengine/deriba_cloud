import { type FormEvent, useId, useState } from "react";
import { post, remove } from "./api";
import { Confirmed, DialogButton } from "./DialogButton";
import { Problem } from "./parts";
import { useClick } from "./useClick";

interface DeleteCompanyProps {
  company: { id: number; name: string };
  onDeleted: (done: string) => unknown;
}

/** Requires the name of the company, because the deletion is permanent. */
export function DeleteCompany({ company: { id, name }, onDeleted }: DeleteCompanyProps) {
  const { isSending, problem, click } = useClick();
  const [typed, setTyped] = useState("");
  const consequence = useId();
  const isSame = typed.trim() === name;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!isSame) return;
    const done = `The company ${name} was deleted.`;
    void click(async () => {
      await post("/company/delete", { company_id: id, name }, { done });
      await onDeleted(done);
    });
  }

  return (
    <DialogButton label="Delete company" className="button danger" title={`Delete ${name}?`} warning={consequence}>
      {(cancel) => (
        <form className="flow" onSubmit={submit}>
          <p id={consequence}>
            Deriba permanently deletes the list of members, the measurements and the history of all Macs, the rules, the notifications, the
            tasks, the API key and the activity log. Deriba stays installed on the Macs, but the server no longer accepts their data.
          </p>
          <label className="field">
            Enter {name} to confirm the deletion
            <input autoComplete="off" value={typed} onChange={(event) => setTyped(event.target.value)} />
          </label>
          {problem && <Problem>{problem}</Problem>}
          <div className="buttons">
            {cancel}
            <button type="submit" className="button danger" aria-disabled={isSending || !isSame}>
              Delete company
            </button>
          </div>
        </form>
      )}
    </DialogButton>
  );
}

/** Available for all roles. The server refuses the last owner of a company. */
export const DeleteAccount = () => (
  <Confirmed
    label="Delete account"
    className="button danger"
    title="Delete your account?"
    yes="Delete account"
    onYes={async () => {
      await remove("/me", { next: "/" });
      location.assign("/");
    }}
  >
    Deriba permanently deletes your account, removes you from all companies and withdraws the open invitations that you have sent. The
    companies keep their Macs and their measurements, while your e-mail address remains in their activity logs for up to one year.
  </Confirmed>
);
