import { type Now, post } from "./api";
import { Problem } from "./parts";
import { useClick } from "./useClick";

interface InvitationsProps {
  invitations: Now["invitations"];
  isMain: boolean;
  onAnswer: () => unknown;
}

/** Anybody can create a company with a well-known name, so the page shows the address of the person who sent the invitation. */
export function Invitations({ invitations, isMain, onAnswer }: InvitationsProps) {
  const { isSending, problem, click } = useClick();

  const answer = (id: number, reply: "yes" | "no") =>
    click(async () => {
      await post(`/invitations/${id}/answer`, { reply });
      await onAnswer();
    });

  return (
    <>
      {invitations.map((invitation, index) => (
        <article key={invitation.id} className="card flow" aria-labelledby={`invitation-${invitation.id}`}>
          <h2 id={`invitation-${invitation.id}`}>
            {invitation.inviter} invited you to join {invitation.company}.
          </h2>
          <p>Join only if you know this e-mail address, because anybody can create a company under a well-known name.</p>
          <div className="buttons">
            <button
              type="button"
              className={isMain && index === 0 ? "button main" : "button"}
              aria-disabled={isSending}
              onClick={() => answer(invitation.id, "yes")}
            >
              Join {invitation.company}
            </button>
            <button type="button" className="button" aria-disabled={isSending} onClick={() => answer(invitation.id, "no")}>
              Decline
            </button>
          </div>
        </article>
      ))}
      {problem && <Problem>{problem}</Problem>}
    </>
  );
}
