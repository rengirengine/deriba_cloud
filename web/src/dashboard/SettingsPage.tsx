"use client";

import { type FormEvent, type ReactNode, useState } from "react";
import { AddMacs } from "./AddMacs";
import { AgentsInProfile, SAVED_IN_PROFILE } from "./Agents";
import { type Company, type Now, type Outcome, post, type Settings } from "./api";
import { CompanyChoice } from "./CompanyChoice";
import { DeleteAccount, DeleteCompany } from "./Deletion";
import { Confirmed } from "./DialogButton";
import { Choice, Field } from "./Field";
import { Problem, Result, Section, Status, Waiting } from "./parts";
import { SEATS_REQUESTED, SeatsOfCompany } from "./Seats";
import { changeSearch, useAddress } from "./useAddress";
import { useClick } from "./useClick";
import { useOutcome } from "./useOutcome";
import { usePolled } from "./usePolled";
import { useTitle } from "./useTitle";

type Level = Settings["company"]["level"];

const LEVELS: { value: Level; label: string }[] = [
  {
    value: "alone",
    label: "Restart Wi-Fi, request a new IP address and clear the DNS cache automatically, and ask for permission before all other repairs",
  },
  { value: "ask", label: "Ask for permission before all repairs" },
  { value: "advise", label: "Explain the problem and suggest a solution without making repairs" },
];

/** Settings of one company and of the account. */
export function SettingsPage() {
  // The address contains the company, so that it stays selected after a new sign-in.
  const search = useAddress()?.searchParams;
  const { document: now, problem, read } = usePolled<Now>("/now", 60);
  const [outcome, setOutcome] = useOutcome();
  useTitle("Settings");

  function deleted(done: string) {
    setOutcome({ text: done, isProblem: false });
    changeSearch({ company: "" });
    return read();
  }

  const company = now?.companies.find(({ id }) => id === Number(search?.get("company"))) ?? now?.companies[0];
  const account = (
    <Section title="Account" id="account">
      <div className="buttons">
        <DeleteAccount />
      </div>
    </Section>
  );
  return (
    <>
      <h1 tabIndex={-1}>Settings</h1>
      <Result outcome={outcome} />
      {!now ? (
        <Waiting problem={problem} onTryAgain={read} />
      ) : !company ? (
        <>
          <p>
            You do not belong to a company yet. <a href="/app/">Create a company</a>, or ask an administrator of your company to invite you.
          </p>
          {account}
        </>
      ) : (
        <>
          <CompanyChoice companies={now.companies} value={company.id} onChange={(id) => changeSearch({ company: String(id) })} />
          {company.may.includes("rules") ? (
            <SettingsOfCompany key={company.id} company={company} onOutcome={setOutcome} onDeleted={deleted}>
              {account}
            </SettingsOfCompany>
          ) : (
            <>
              <p>
                Only administrators and owners can view and change the settings of {company.name}.{" "}
                <a href={`/app/team/?company=${company.id}`}>View the administrators</a>
              </p>
              {account}
            </>
          )}
        </>
      )}
    </>
  );
}

interface SettingsOfCompanyProps {
  company: Company;
  onOutcome: (outcome: Outcome) => void;
  onDeleted: (done: string) => unknown;
  /** The section of the account, which does not depend on the company. */
  children: ReactNode;
}

function SettingsOfCompany({ company: { id, may }, onOutcome, onDeleted, children }: SettingsOfCompanyProps) {
  const { document: settings, problem, read } = usePolled<Settings>(`/settings?company_id=${id}`, 60);
  const [isLinkNew, setLinkNew] = useState(false);
  if (!settings)
    return (
      <>
        <Waiting problem={problem} onTryAgain={read} />
        {children}
      </>
    );

  const { company, rules, messages, llm, plan } = settings;
  const isPaying = plan?.state === "active" || plan?.state === "past_due";
  const isConnected = messages.slack || messages.teams || messages.ticket_email !== "";
  const mayChangeCompany = may.includes("company");

  /** The page displays the confirmation only after a new sign-in. Otherwise, the changed setting displays its own. */
  async function change(values: Record<string, unknown>, done: string) {
    onOutcome({ text: "", isProblem: false });
    await post("/settings", { company_id: id, ...values }, { done });
    await read();
  }

  async function changeSeats(seats: number) {
    await post("/plan/change", { company_id: id, seats }, { done: SEATS_REQUESTED });
    await read();
  }

  const sections = [
    ["repairs", "Repairs"],
    ["notifications", "Notifications"],
    ["macs", "Add Macs"],
    ["questions", "Claude or ChatGPT"],
    ...(plan ? [["seats", "Seats"]] : []),
    ...(mayChangeCompany ? [["company", "Company"]] : []),
    ["account", "Account"],
  ];
  return (
    <div className="with-contents">
      <nav aria-label="Settings">
        <ul>
          {sections.map(([section, title]) => (
            <li key={section}>
              <a href={`#${section}`}>{title}</a>
            </li>
          ))}
        </ul>
      </nav>
      <div>
        {problem && <Problem>{problem}</Problem>}

        <Section title="Repairs" id="repairs">
          <p>
            This setting applies to all Macs unless their configuration profile contains a stricter one. If a repair requires permission,
            the user of the Mac can give it. The help desk and the administrators can also approve most repairs in the dashboard while the
            Mac is online.
          </p>
          <LevelForm present={company.level} onSave={(level) => change({ level }, "The setting for repairs was saved.")} />
          <h3>Rules</h3>
          <p>
            With rules, you can prohibit repairs or pause the automatic repairs and the notifications for all Macs, an office or one Mac. To
            create a rule, enter an instruction on the <a href="/app/">Overview</a> page, for example “Never disconnect the VPN” or “Pause
            repairs in Berlin until Monday”.
          </p>
          {rules.length === 0 && <p>Your company has not created any rules yet.</p>}
          <ul className="lines">
            {rules.map((rule) => (
              <li key={rule.id}>
                <span>
                  {rule.sentence} {rule.by && <span className="secondary">Created by {rule.by}</span>}
                </span>
                <Confirmed
                  label="Remove"
                  name={`Remove the rule: ${rule.sentence}`}
                  className="link"
                  title="Remove this rule?"
                  yes="Remove"
                  onYes={() => change({ withdraw_rule: rule.id }, "The rule was removed.")}
                >
                  Deriba will stop following the rule “{rule.sentence}”. If you want to restore the rule later, you have to create it again.
                </Confirmed>
              </li>
            ))}
          </ul>
        </Section>

        <Section title="Notifications" id="notifications">
          <p>
            Deriba notifies you if an office is offline for 3 minutes, if it does not receive any data from a server for 10 minutes between
            7:00 and 22:00, or if a repair waits 2 minutes for permission. Deriba recognizes such an outage if at least three Macs in the
            office lose their connection at the same time. Another notification follows when the office is online again or when somebody has
            approved or postponed the repair. At 8:00, Deriba sends a summary of the open problems and questions, the automatic repairs and
            the office problems of the last 24 hours, unless there is nothing to report. The questions include new Macs that an
            administrator has to confirm.
          </p>
          <p>
            {isConnected
              ? "Deriba sends the notifications only to the services that you have connected."
              : "All members receive the notifications by e-mail until you connect one of the services below. Afterwards, Deriba sends the notifications only to the connected services."}{" "}
            Owners receive messages about costs immediately and always by e-mail.
          </p>
          <Connection
            name="Slack"
            verbs={CONNECT}
            isSet={messages.slack}
            state={messages.slack ? "Connected" : "Not connected"}
            field={{
              label: "Webhook URL from Slack",
              type: "url",
              hint: "Create an incoming webhook for a channel in Slack and enter its URL, which begins with https://hooks.slack.com/services/.",
            }}
            consequence={`Deriba will delete the webhook URL and stop sending notifications to Slack. ${TO_MEMBERS}`}
            onSave={(slack_webhook) =>
              change(
                { slack_webhook },
                slack_webhook ? "Deriba now sends notifications to Slack." : "Deriba no longer sends notifications to Slack.",
              )
            }
          />
          <Connection
            name="Microsoft Teams"
            verbs={CONNECT}
            isSet={messages.teams}
            state={messages.teams ? "Connected" : "Not connected"}
            field={{
              label: "Workflow URL from Microsoft Teams",
              type: "url",
              hint: "Create a workflow in Microsoft Teams that posts webhook requests to a channel, and enter its URL.",
            }}
            consequence={`Deriba will delete the workflow URL and stop sending notifications to Microsoft Teams. ${TO_MEMBERS}`}
            onSave={(teams_webhook) =>
              change(
                { teams_webhook },
                teams_webhook
                  ? "Deriba now sends notifications to Microsoft Teams."
                  : "Deriba no longer sends notifications to Microsoft Teams.",
              )
            }
          />
          <Connection
            name="Ticket system"
            verbs={CONNECT}
            isSet={messages.ticket_email !== ""}
            state={messages.ticket_email || "Not connected"}
            field={{
              label: "E-mail address of your ticket system",
              type: "email",
              hint: "Deriba sends a confirmation link to this address. Your ticket system receives the notifications after somebody has opened the link and confirmed the address within 14 days.",
            }}
            consequence={`Deriba will stop sending notifications to ${messages.ticket_email}. ${TO_MEMBERS} Before Deriba can use the address again, somebody has to confirm it a second time.`}
            onSave={(ticket_email) =>
              change(
                { ticket_email },
                ticket_email
                  ? `Deriba sent a confirmation link to ${ticket_email}.`
                  : "Deriba no longer sends notifications to your ticket system.",
              )
            }
          />
          {messages.asked_ticket_email && (
            <TicketQuestion
              email={messages.asked_ticket_email}
              // The confirmed address stays connected.
              onWithdraw={() => change({ ticket_email: messages.ticket_email }, "The confirmation link is no longer valid.")}
            />
          )}
        </Section>

        <Section title="Add Macs" id="macs">
          <AddMacs settings={settings} isMain={false}>
            <AgentsInProfile
              tasks={settings.agent_tasks}
              folder={settings.agent_folder}
              onSave={(agent_tasks, agent_folder) => change({ agent_tasks, agent_folder }, SAVED_IN_PROFILE)}
            />
          </AddMacs>
          <h3>Replace the link</h3>
          <p>
            Anybody who has the link can add Macs to your company, but cannot see your data. Replace the link if it has reached people
            outside of your company.
          </p>
          <div className="buttons">
            <Confirmed
              label="Replace link"
              className="button"
              title={`Replace the link of ${company.name}?`}
              yes="Replace link"
              onYes={async () => {
                setLinkNew(false);
                await change({ replace_code: true }, "The link for new Macs was replaced.");
                setLinkNew(true);
              }}
            >
              Nobody will be able to add Macs with the current link or with the configuration profiles that contain it. You cannot restore
              the link, but Macs that are already connected stay connected.
            </Confirmed>
            <Status>
              {isLinkNew &&
                "The link was replaced. Copy the new link at the top of this section, or upload the new profile to your device management."}
            </Status>
          </div>
        </Section>

        <Section title="Claude or ChatGPT" id="questions">
          {!llm ? (
            <p>
              If an owner has added an API key from Anthropic or OpenAI, Claude or ChatGPT answers questions about your Macs and explains
              problems that Deriba cannot repair. <a href={`/app/team/?company=${id}`}>View the owners</a>
            </p>
          ) : (
            <>
              <p>
                {llm.service
                  ? `${SERVICES[llm.service]} answers questions about your Macs and explains problems that Deriba cannot repair. Your company has used ${dollars(llm.used_dollars)} of its monthly limit of ${dollars(llm.monthly_limit_dollars)}.`
                  : "Claude, a service of Anthropic, and ChatGPT, a service of OpenAI, can answer questions about your Macs and explain problems that Deriba cannot repair. To use one of them, add an API key from Anthropic or OpenAI, which charges your company directly. Repairs do not require an API key."}
              </p>
              <p>
                {PROVIDERS[llm.service]} receives the question, the rules, the current problems and the data about your Macs that the answer
                requires, such as their macOS versions, repairs and measurements. Deriba replaces IP addresses, e-mail addresses and the
                names of Macs, people and offices with placeholders.
              </p>
              <Connection
                name="API key"
                verbs={{ add: "Add", remove: "Delete" }}
                isSet={llm.service !== ""}
                state={llm.service ? `Saved for ${SERVICES[llm.service]}` : "Not added"}
                field={{
                  label: "API key from Anthropic or OpenAI",
                  type: "password",
                  hint: "The keys of Anthropic begin with sk-ant- and the keys of OpenAI with sk-. Deriba stores the key in encrypted form and does not display it again.",
                }}
                consequence={
                  llm.service &&
                  `Without the key, ${SERVICES[llm.service]} can no longer answer questions about your Macs or explain problems that Deriba cannot repair. The repairs do not depend on the key, which you can add again at any time.`
                }
                onSave={(llm_key) => change({ llm_key }, llm_key ? "The API key was saved." : "The API key was deleted.")}
              />
              {llm.service && (
                <Field
                  label="Monthly limit in US dollars"
                  hint={`The limit also applies to questions that employees ask in Deriba on their Macs. When your company reaches the limit, Deriba informs the owners by e-mail and does not use ${SERVICES[llm.service]} until the next month begins or an owner raises the limit.`}
                  type="number"
                  initial={String(llm.monthly_limit_dollars)}
                  save="Save the monthly limit"
                  onSave={(limit) => change({ monthly_limit_dollars: Number(limit) }, "The monthly limit was saved.")}
                />
              )}
            </>
          )}
        </Section>

        {plan && (
          <Section title="Seats" id="seats">
            <SeatsOfCompany company={id} zone={company.time_zone} plan={plan} onChange={changeSeats} />
          </Section>
        )}

        {mayChangeCompany && (
          <Section title="Company" id="company">
            <Field
              label="Name"
              hint="Employees see this name in Deriba on their Macs."
              initial={company.name}
              save="Save the name"
              onSave={(name) => change({ name }, "The name was saved.")}
            />
            <Field
              label="Time zone"
              hint="The time zone applies to all times in this dashboard and in the notifications, including the summary at 8:00."
              initial={company.time_zone}
              save="Save the time zone"
              options={[...new Set([company.time_zone, ...Intl.supportedValuesOf("timeZone")])]}
              onSave={(time_zone) => change({ time_zone }, "The time zone was saved.")}
            />
            {isPaying ? (
              <p>Before you can delete the company, you have to cancel its seats and wait until the paid month has ended.</p>
            ) : (
              <div className="buttons">
                <DeleteCompany company={company} onDeleted={onDeleted} />
              </div>
            )}
          </Section>
        )}
        {children}
      </div>
    </div>
  );
}

const dollars = (amount: number) => `$${amount.toFixed(2)}`;

function TicketQuestion({ email, onWithdraw }: { email: string; onWithdraw: () => Promise<unknown> }) {
  const { isSending, problem, click } = useClick();
  return (
    <>
      <p>
        Somebody still has to open the link that Deriba sent to {email} and confirm the address.{" "}
        <button type="button" className="link" aria-disabled={isSending} onClick={() => click(onWithdraw)}>
          Cancel the request
        </button>
      </p>
      {problem && <Problem>{problem}</Problem>}
    </>
  );
}

function LevelForm({ present, onSave }: { present: Level; onSave: (level: Level) => Promise<unknown> }) {
  const { isSending, isDone, problem, click } = useClick();
  const [chosen, setChosen] = useState<Level>();
  const level = chosen ?? present;
  const isSame = level === present;

  function save(event: FormEvent) {
    event.preventDefault();
    if (isSame) return;
    void click(async () => {
      await onSave(level);
      setChosen(undefined);
    });
  }

  return (
    <form className="flow" onSubmit={save}>
      <Choice legend="Repairs" hidesLegend options={LEVELS} value={level} onChange={setChosen} />
      {problem && <Problem>{problem}</Problem>}
      <div className="buttons">
        <button type="submit" className="button" aria-label="Save the setting for repairs" aria-disabled={isSending || isSame}>
          Save
        </button>
        <Status>{isDone && chosen === undefined && "Saved."}</Status>
      </div>
    </form>
  );
}

const CONNECT = { add: "Connect", remove: "Disconnect" };
const TO_MEMBERS = "If no other service is connected, all members will receive the notifications by e-mail.";
const SERVICES = { claude: "Claude", chatgpt: "ChatGPT" };
const PROVIDERS = { claude: "Anthropic", chatgpt: "OpenAI", "": "Anthropic or OpenAI" };

interface ConnectionProps {
  name: string;
  verbs: { add: string; remove: string };
  isSet: boolean;
  state: string;
  field: { label: string; type: "url" | "email" | "password"; hint: string };
  /** What happens after the removal. */
  consequence: string;
  onSave: (value: string) => Promise<unknown>;
}

/** A service or a key. The server does not return the saved value, so removing it requires confirmation. */
function Connection({ name, verbs, isSet, state, field, consequence, onSave }: ConnectionProps) {
  const [isOpen, setOpen] = useState(false);
  return (
    <>
      <div className="connection">
        <strong>{name}</strong>
        <Status>{state}</Status>
        {isSet ? (
          <Confirmed
            label={verbs.remove}
            name={`${verbs.remove} ${name}`}
            className="link"
            title={`${verbs.remove} ${name}?`}
            yes={verbs.remove}
            onYes={async () => {
              await onSave("");
              setOpen(false);
            }}
          >
            {consequence}
          </Confirmed>
        ) : (
          <button
            type="button"
            className="link"
            aria-label={`${verbs.add} ${name}`}
            aria-expanded={isOpen}
            onClick={() => setOpen(!isOpen)}
          >
            {verbs.add}
          </button>
        )}
      </div>
      {isOpen && !isSet && <Field {...field} save={`Save ${name}`} onSave={onSave} />}
    </>
  );
}
