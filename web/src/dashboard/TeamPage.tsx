"use client";

import { type FormEvent, type ReactNode, useId, useState } from "react";
import { type Now, type Outcome, post, type Role, type Team } from "./api";
import { CompanyChoice } from "./CompanyChoice";
import { Confirmed, DialogButton } from "./DialogButton";
import { Problem, Result, Section, Waiting, ZoneNote } from "./parts";
import { dayAndClock } from "./times";
import { changeSearch, useAddress } from "./useAddress";
import { useClick } from "./useClick";
import { useOutcome } from "./useOutcome";
import { usePolled } from "./usePolled";
import { useTitle } from "./useTitle";

/** The people of a company, their roles and the activity log. All roles can read it. */
export function TeamPage() {
  const search = useAddress()?.searchParams;
  const { document: now, problem, read } = usePolled<Now>("/now", 60);
  const [outcome, setOutcome] = useOutcome();
  useTitle("Team");
  const company = now?.companies.find(({ id }) => id === Number(search?.get("company"))) ?? now?.companies[0];
  return (
    <>
      <h1 tabIndex={-1}>Team</h1>
      {!now ? (
        <Waiting problem={problem} onTryAgain={read} />
      ) : !company ? (
        <>
          <Result outcome={outcome} />
          <p>
            You do not belong to a company yet. <a href="/app/">Create a company</a>, or ask an administrator of your company to invite you.
          </p>
        </>
      ) : (
        <>
          <CompanyChoice companies={now.companies} value={company.id} onChange={(id) => changeSearch({ company: String(id) })} />
          <TeamOfCompany key={company.id} id={company.id} zone={company.zone} outcome={outcome} onOutcome={setOutcome} />
        </>
      )}
    </>
  );
}

/** A member of the company, or a person with an open invitation. */
interface Member {
  email: string;
  name: string;
  role: Role;
  isYou: boolean;
  isInvited: boolean;
}

interface TeamOfCompanyProps {
  id: number;
  zone: string;
  outcome: Outcome;
  onOutcome: (outcome: Outcome) => void;
}

function TeamOfCompany({ id, zone, outcome, onOutcome }: TeamOfCompanyProps) {
  const { document: team, problem, read } = usePolled<Team>(`/team?company_id=${id}`, 60);
  if (!team) return <Waiting problem={problem} onTryAgain={read} />;

  const { company, you, roles, may_give, activity } = team;
  const members: Member[] = [
    ...team.people.map(({ email, name, role, is_you }) => ({ email, name: name || email, role, isYou: is_you, isInvited: false })),
    ...team.invited.map(({ email, role }) => ({ email, name: email, role, isYou: false, isInvited: true })),
  ];
  // The highest role first, and within a role the order of the server.
  const rank = (role: Role) => roles.findIndex((entry) => entry.role === role);
  members.sort((one, other) => rank(other.role) - rank(one.role));
  const nameOf = (role: Role) => roles.find((entry) => entry.role === role)?.name ?? role;
  const given = roles.filter(({ role }) => may_give.includes(role));

  async function change(path: string, values: { email: string; role?: Role }, done: string) {
    await post(path, { company_id: id, ...values }, { done });
    onOutcome({ text: done, isProblem: false });
    await read();
  }

  return (
    <>
      <p>
        Your role in {company.name} is <strong>{nameOf(you.role)}</strong>. {limitOf(team)}
      </p>
      <Result outcome={problem ? { text: problem, isProblem: true } : outcome} />
      {given.length > 0 && (
        <DialogButton label="Invite a person" className="button main" title={`Invite a person to ${company.name}`}>
          {(cancel, close) => (
            <RoleForm
              roles={given}
              button="Send invitation"
              cancel={cancel}
              onSave={async (role, email) => {
                await change("/team/invite", { email, role }, `Deriba sent an invitation to ${email}.`);
                close();
              }}
            />
          )}
        </DialogButton>
      )}
      <table className="members">
        <caption className="only-for-screen-readers">Members</caption>
        <thead>
          <tr>
            <th scope="col">Person</th>
            <th scope="col" className="wide">
              E-mail
            </th>
            <th scope="col">Role</th>
            <th scope="col">Actions</th>
          </tr>
        </thead>
        <tbody>
          {members.map((member) => (
            <tr key={member.email}>
              <th scope="row">
                {member.name}
                {member.isYou && " (you)"}
                {member.name !== member.email && <span className="narrow secondary">{member.email}</span>}
              </th>
              <td className="wide">{member.email}</td>
              <td>
                {nameOf(member.role)}
                {member.isInvited && <span className="secondary">, invited</span>}
              </td>
              <td>
                <Actions member={member} team={team} roles={given} onChange={change} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <Section title="Roles">
        <p>All roles include the permissions of the roles that are listed below them.</p>
        <dl>
          {roles.toReversed().map(({ role, name, summary }) => (
            <div key={role}>
              <dt>{name}</dt>
              <dd>{summary}</dd>
            </div>
          ))}
        </dl>
      </Section>
      <Section title="Activity">
        <p>
          {activity.length === 0
            ? "Nobody has started a repair, sent a task or changed a setting yet."
            : "Deriba displays the latest 50 entries to all members and deletes entries after one year."}
        </p>
        <ul className="lines">
          {activity.map((entry, index) => (
            <li key={index}>
              <time dateTime={entry.at}>{dayAndClock(entry.at, zone)}</time>
              <span>
                {members.find(({ email }) => email === entry.person)?.name ?? entry.person}: {entry.text}
              </span>
            </li>
          ))}
        </ul>
        {activity.length > 0 && <ZoneNote zones={[zone]} />}
      </Section>
    </>
  );
}

interface ActionsProps {
  member: Member;
  team: Team;
  roles: Team["roles"];
  onChange: (path: string, values: { email: string; role?: Role }, done: string) => Promise<void>;
}

/** The available actions for one person. The last owner cannot leave. */
function Actions({ member: { email, name, role, isYou, isInvited }, team, roles, onChange }: ActionsProps) {
  const isLastOwner = role === "owner" && !isInvited && team.people.filter((person) => person.role === "owner").length === 1;
  if (isLastOwner) return null;
  const mayChange = team.may_give.includes(role);
  const mayInvite = role === "admin" || role === "owner";
  if (!mayChange && !isYou) return null;
  const { company } = team;
  return (
    <span className="actions">
      {mayChange && (
        <DialogButton label="Change role" name={`Change role of ${name}`} className="link" title={`Role of ${name}`}>
          {(cancel, close) => (
            <RoleForm
              roles={roles}
              present={role}
              button="Save"
              cancel={cancel}
              onSave={async (chosen) => {
                const title = roles.find((entry) => entry.role === chosen)!.name;
                await onChange("/team/role", { email, role: chosen }, `${name} now has the role ${title}.`);
                close();
              }}
            />
          )}
        </DialogButton>
      )}
      {isYou ? (
        <Confirmed
          label="Leave"
          name={`Leave ${company.name}`}
          className="link danger"
          title={`Leave ${company.name}?`}
          yes="Leave"
          onYes={async () => {
            await post("/team/remove", { company_id: company.id, email }, { done: `You have left ${company.name}.` });
            location.reload();
          }}
        >
          You will immediately lose access to {company.name} until somebody invites you again.
          {mayInvite && " The open invitations that you have sent will become invalid."}
        </Confirmed>
      ) : isInvited ? (
        <Confirmed
          label="Withdraw"
          name={`Withdraw the invitation to ${name}`}
          className="link danger"
          title={`Withdraw the invitation to ${name}?`}
          yes="Withdraw"
          onYes={() => onChange("/team/remove", { email }, `The invitation to ${name} was withdrawn.`)}
        >
          This person can no longer join {company.name} with the current invitation. You can send a new invitation at any time.
        </Confirmed>
      ) : (
        <Confirmed
          label="Remove"
          name={`Remove ${name}`}
          className="link danger"
          title={`Remove ${name} from ${company.name}?`}
          yes="Remove"
          onYes={() => onChange("/team/remove", { email }, `${name} was removed from ${company.name}.`)}
        >
          {name} will immediately lose access to {company.name} until somebody sends a new invitation.
          {mayInvite &&
            " The open invitations that this person has sent will become invalid. If this person knows the link for new Macs, or can read the notifications in Slack, Microsoft Teams or your ticket system, replace the link and the connections in Settings."}
        </Confirmed>
      )}
    </span>
  );
}

interface RoleFormProps {
  roles: Team["roles"];
  /** The current role. Without it, the form also asks for the e-mail address. */
  present?: Role;
  button: string;
  cancel: ReactNode;
  onSave: (role: Role, email: string) => Promise<void>;
}

function RoleForm({ roles, present, button, cancel, onSave }: RoleFormProps) {
  const { isSending, problem, click } = useClick();
  const [role, setRole] = useState(present);
  const [email, setEmail] = useState("");
  const hint = useId();
  const isSame = present !== undefined && role === present;

  function save(event: FormEvent) {
    event.preventDefault();
    if (role && !isSame) void click(() => onSave(role, email.trim()));
  }

  return (
    <form className="flow" onSubmit={save}>
      {!present && (
        <>
          <label className="field">
            E-mail address
            <input
              type="email"
              required
              autoFocus
              autoComplete="off"
              aria-describedby={hint}
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
          <p id={hint} className="secondary">
            Deriba sends an invitation to this address. The person can join after signing in with the same address.
          </p>
        </>
      )}
      <fieldset className="choices">
        <legend className={present && "only-for-screen-readers"}>Role</legend>
        {roles.map((entry) => (
          <label key={entry.role}>
            <input type="radio" name="role" required checked={role === entry.role} onChange={() => setRole(entry.role)} />
            <span>
              <strong>{entry.name}</strong> <span>{entry.summary}</span>
            </span>
          </label>
        ))}
      </fieldset>
      {problem && <Problem>{problem}</Problem>}
      <div className="buttons">
        <button type="submit" className="button main" aria-disabled={isSending || isSame}>
          {button}
        </button>
        {cancel}
      </div>
    </form>
  );
}

/** What this person cannot do alone. The text names at most two people with more permissions. It prefers administrators,
 * because owners should receive fewer requests. */
function limitOf({ people, may_give, roles }: Team): string {
  const owners = people.filter((person) => person.role === "owner");
  if (may_give.length === roles.length)
    return owners.length > 1 ? "" : "As the only owner, you have to make another person an owner before you can leave.";
  const admins = people.filter((person) => person.role === "admin");
  const able = may_give.length > 0 || admins.length === 0 ? owners : admins;
  const names = able.slice(0, 2).map((person) => person.name || person.email);
  const what = may_give.length > 0 ? "manage administrators or owners" : "invite people or change roles";
  return `If you want to ${what}, ask ${names.join(" or ")}.`;
}
