"use client";

import { useState } from "react";
import { type OneMac, patch, post, remove } from "./api";
import { CardView, resultOf } from "./CardView";
import { Confirmed } from "./DialogButton";
import { SEARCH_OF_MACS } from "./MacsPage";
import { hoursOf, Measurements } from "./Measurements";
import { Problem, Result, Section, Status, Waiting } from "./parts";
import { Tasks } from "./Tasks";
import { ago, dayAndClock, dayName, span } from "./times";
import { useAddress } from "./useAddress";
import { useClick } from "./useClick";
import { useOutcome } from "./useOutcome";
import { usePolled } from "./usePolled";
import { useTitle } from "./useTitle";

const FIRST_LINES = 10;

/** Whether the person is waiting for a repair or a task. */
const isBusy = (mac?: OneMac) => mac?.card?.state === "working" || mac?.tasks.some(({ state }) => state === "waiting" || state === "running");

export function MacPage() {
  const address = useAddress();
  const id = address?.searchParams.get("id");
  const [period, setPeriod] = useState({ hours: 24, back: 0 });
  const path = id ? `/macs/${encodeURIComponent(id)}?hours=${hoursOf(period)}` : undefined;
  const { document: mac, isOld, readAt, problem, isMissing, read } = usePolled<OneMac>(path, (mac) => (isBusy(mac) ? 3 : 15));
  const [outcome, setOutcome] = useOutcome();
  const { isSending, problem: refusal, click } = useClick();
  useTitle(mac?.name ?? "Mac");

  const back = `/app/macs/${(address && sessionStorage.getItem(SEARCH_OF_MACS)) ?? ""}`;
  const wayBack = (
    <p>
      <a href={back}>Back to Macs</a>
    </p>
  );
  if (!mac)
    return (
      <>
        {wayBack}
        <h1>Mac</h1>
        <Waiting problem={problem} onTryAgain={isMissing ? undefined : read} />
      </>
    );

  const { card } = mac;
  return (
    <>
      {wayBack}
      <header>
        <h1 tabIndex={-1}>{mac.name}</h1>
        <p className={mac.has_problem ? "problem" : undefined}>{mac.state}</p>
      </header>
      <Result outcome={problem && !isOld ? { text: problem, isProblem: true } : outcome} />
      <div className="columns">
        <div className="flow">
          {refusal && <Problem>{refusal}</Problem>}
          {card && (
            <CardView
              key={card.id}
              // Omit the link if it leads to this page.
              card={card.mac_ids.length === 1 ? { ...card, mac_ids: [] } : card}
              heading="h2"
              isMain
              onAnswer={(answered) => {
                setOutcome(resultOf(answered));
                return read();
              }}
            />
          )}
          {mac.fix && (
            <>
              <p>{mac.fix_risk}</p>
              <button
                type="button"
                className={card?.yes ? "button" : "button main"}
                aria-disabled={isSending}
                onClick={() =>
                  click(async () => {
                    await post(`/macs/${mac.id}/fix`);
                    await read();
                  })
                }
              >
                {mac.fix}
              </button>
            </>
          )}
          {mac.is_outside_plan ? (
            <p>
              You cannot see the measurements and the history of this Mac because it does not have a seat. Deriba continues to repair its
              connection and to store its measurements, which you can see again as soon as an owner has added seats in Settings.
            </p>
          ) : (
            <>
              <Section title="Measurements">
                {mac.is_private ? (
                  <p>
                    This Mac is at a location that nobody has named as an office. Deriba treats the location as a home and does not send the
                    measurements to your company. If at least three Macs use the same network, Deriba asks on the Overview page whether the
                    location is an office.
                  </p>
                ) : (
                  <>
                    <p>
                      If pings to the servers on the internet are lost while the router responds, the cause is beyond the router, for
                      example at your internet provider.
                    </p>
                    <Measurements mac={mac} isOld={isOld} problem={problem} readAt={readAt} period={period} onPeriod={setPeriod} />
                  </>
                )}
              </Section>
              <History mac={mac} />
              <Tasks mac={mac} onChange={read} />
            </>
          )}
        </div>
        <Section title="Details">
          <Details mac={mac} back={back} onChange={read} />
        </Section>
      </div>
    </>
  );
}

function Details({ mac, back, onChange }: { mac: OneMac; back: string; onChange: () => Promise<void> }) {
  const { isSending, isDone, problem, click } = useClick();
  const facts = [
    ["User", mac.person],
    ["Office", mac.place],
    ["Company", mac.company],
    ["Model", mac.model],
    ["macOS version", mac.os_version],
    ["Deriba version", mac.deriba_version],
    ["Last report", ago(mac.last_contact_at)],
  ].filter(([, value]) => value);
  const mayChange = mac.may.includes("macs");
  const canBeServer = mayChange && !mac.is_portable;
  return (
    <>
      <dl>
        {facts.map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {(canBeServer || mac.is_server) && (
        <div className="flow">
          {canBeServer ? (
            <fieldset className="choices">
              <label>
                <input
                  type="checkbox"
                  checked={mac.is_server}
                  aria-disabled={isSending}
                  aria-describedby="server"
                  onChange={(event) => {
                    const is_server = event.target.checked;
                    void click(async () => {
                      await patch(`/macs/${mac.id}`, { is_server });
                      await onChange();
                    });
                  }}
                />
                <span>This Mac is a server</span>
              </label>
            </fieldset>
          ) : (
            <p>This Mac is a server.</p>
          )}
          <p id="server" className="secondary">
            Deriba notifies your company if it has not received any data from a server for 10 minutes. Between 22:00 and 7:00, Deriba waits
            until 8:00 and sends the notification only if the server is still offline, unless an administrator has allowed notifications at
            night. Your company can see the measurements of a server and the exact times of its problems even if the server is not in an
            office.
          </p>
          {problem && <Problem>{problem}</Problem>}
          <Status>{isDone && "Saved."}</Status>
        </div>
      )}
      {mayChange && (
        <div className="buttons">
          <Confirmed
            label="Remove this Mac"
            className="button danger"
            title={`Remove ${mac.name} from ${mac.company}?`}
            yes="Remove"
            onYes={async () => {
              await remove(`/macs/${mac.id}`, { next: back });
              location.assign(back);
            }}
          >
            You can no longer see this Mac and its measurements in the dashboard after the removal, although Deriba stays installed on the
            Mac. If you want to add the Mac again later, replace the link in Settings, under Add Macs, and open the new link on the Mac.
          </Confirmed>
        </div>
      )}
    </>
  );
}

function History({ mac: { log, zone } }: { mac: OneMac }) {
  const [hasAllLines, setAllLines] = useState(false);
  return (
    <Section title="History">
      {log.length === 0 && <p>Deriba did not detect a problem on this Mac in the last 30 days and did not repair its connection.</p>}
      {log.some(({ at }) => !at) && (
        <p>
          If the Mac was not in an office, you can see only the day of the problems and repairs, unless somebody started the repair in this
          dashboard.
        </p>
      )}
      <ul className="lines">
        {log.slice(0, hasAllLines ? undefined : FIRST_LINES).map((line, index) => (
          <li key={index}>
            <time dateTime={line.at ?? line.day}>
              {!line.at ? dayName(line.day, zone) : line.until ? span(line.at, line.until, zone) : dayAndClock(line.at, zone)}
            </time>
            <span>{line.text}</span>
          </li>
        ))}
      </ul>
      {!hasAllLines && log.length > FIRST_LINES && (
        <button type="button" className="button" onClick={() => setAllLines(true)}>
          Show all {log.length} entries
        </button>
      )}
    </Section>
  );
}
