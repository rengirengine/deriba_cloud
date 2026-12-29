"use client";

import { useEffect, useState } from "react";
import type { Mac } from "./api";
import { useCard } from "./CardView";
import { matches, sheet, sorted } from "./macs";
import { Problem, Waiting } from "./parts";
import { ago } from "./times";
import { changeSearch, useAddress } from "./useAddress";
import { usePolled } from "./usePolled";
import { useTitle } from "./useTitle";

/** The filters of the list, so that the page of a Mac can link back to the same view. */
export const SEARCH_OF_MACS = "deriba.macs";

/** Browsers need noticeable time for thousands of rows. */
const FIRST_ROWS = 200;

const VIEWS: { state: string; label: string; has: (mac: Mac) => boolean }[] = [
  { state: "problem", label: "Problems", has: (mac) => mac.has_problem },
  { state: "on", label: "Online", has: (mac) => mac.is_on },
  { state: "", label: "All", has: () => true },
];

const COLUMNS: { field: keyof Mac; label: string }[] = [
  { field: "name", label: "Mac" },
  { field: "state", label: "Status" },
  { field: "person", label: "User" },
  { field: "place", label: "Office" },
  { field: "company", label: "Company" },
  { field: "os_version", label: "macOS" },
  { field: "deriba_version", label: "Deriba" },
  { field: "last_contact_at", label: "Last report" },
];

/** All Macs of the person. Companies have at most a few thousand, so the browser filters and sorts them. */
export function MacsPage() {
  const search = useAddress()?.searchParams;
  const { document: macs, problem, read } = usePolled<Mac[]>("/macs", 10);
  const hasCard = search?.has("card") ?? false;
  const { document: card, problem: problemOfCard } = useCard(search?.get("card") ?? undefined);
  const [hasAllRows, setAllRows] = useState(false);
  useTitle("Macs");
  useEffect(() => sessionStorage.setItem(SEARCH_OF_MACS, location.search), [search]);

  if (!macs || !search)
    return (
      <>
        <h1>Macs</h1>
        <Waiting problem={problem} onTryAgain={read} />
      </>
    );

  if (macs.length === 0)
    return (
      <>
        <h1 tabIndex={-1}>Macs</h1>
        <p>
          Your company has not added any Macs yet. <a href="/app/">Add Macs</a>
        </p>
      </>
    );

  const words = search.get("q") ?? "";
  const state = search.get("state") ?? "";
  const field = COLUMNS.find((column) => column.field === search.get("sort"))?.field;
  const isDown = search.has("down");
  const among = hasCard ? macs.filter((mac) => card?.mac_ids.includes(mac.id)) : macs;
  const view = VIEWS.find((view) => view.state === state) ?? VIEWS[2]!;
  const filtered = among.filter((mac) => view.has(mac) && matches(mac, words));
  const found = field ? sorted(filtered, field, isDown) : filtered;
  const rows = hasAllRows ? found : found.slice(0, FIRST_ROWS);
  const hasCompanies = new Set(macs.map((mac) => mac.company)).size > 1;
  const columns = COLUMNS.filter((column) => column.field !== "company" || hasCompanies);
  const failure = problem || problemOfCard;
  const none = `None of ${hasCard ? "these" : "your"} Macs`;
  const nothing = words.trim()
    ? `${none} match your search. You can search for the name, the user, the office, the status, the model and the macOS version of a Mac.`
    : view.state
      ? `${none} ${view.state === "problem" ? "have a connection problem" : "are online"} at the moment.`
      : "The affected Macs no longer belong to your company.";

  return (
    <>
      <h1 tabIndex={-1}>Macs</h1>
      {failure && <Problem>{failure}</Problem>}
      {hasCard && (
        <p>
          {card && <>Macs with this problem: {card.headline} </>}
          <button type="button" className="link" onClick={() => changeSearch({ card: "" })}>
            Show all Macs
          </button>
        </p>
      )}
      {hasCard && !card ? (
        !problemOfCard && <p>Loading</p>
      ) : (
        <>
          <div className="toolbar">
            <div className="segments" role="group" aria-label="Filter">
              {VIEWS.map(({ state, label, has }) => (
                <button key={state} type="button" aria-pressed={state === view.state} onClick={() => changeSearch({ state })}>
                  {label} {among.filter(has).length}
                </button>
              ))}
            </div>
            <label className="field">
              Search
              <input type="search" autoComplete="off" value={words} onChange={(event) => changeSearch({ q: event.target.value })} />
            </label>
            {/* Narrow screens do not show all column headers. */}
            <label className="field narrow">
              Sort by
              <select value={field ?? ""} onChange={(event) => changeSearch({ sort: event.target.value, down: "" })}>
                <option value="">Problems first</option>
                {columns.map((column) => (
                  <option key={column.field} value={column.field}>
                    {column.label}
                  </option>
                ))}
              </select>
            </label>
            {found.length > 0 && (
              <button type="button" className="button" onClick={() => save(sheet(found), "Macs.csv")}>
                Export as CSV
              </button>
            )}
          </div>
          <p role="status" className="secondary">
            {found.length === 0 ? nothing : `${found.length} of ${macs.length} Macs`}
          </p>
          {found.length > 0 && (
            <table className="macs">
              <caption className="only-for-screen-readers">Macs</caption>
              <thead>
                <tr>
                  {columns.map((column) => {
                    const isSorted = column.field === field;
                    return (
                      <th
                        key={column.field}
                        scope="col"
                        className={column.field === "name" || column.field === "state" ? undefined : "wide"}
                        aria-sort={isSorted ? (isDown ? "descending" : "ascending") : undefined}
                      >
                        <button type="button" onClick={() => changeSearch({ sort: column.field, down: isSorted && !isDown ? "1" : "" })}>
                          {column.label}
                        </button>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {rows.map((mac) => (
                  <tr key={mac.id}>
                    <th scope="row">
                      <a href={`/app/mac/?id=${mac.id}`}>{mac.name}</a>
                      <span className="narrow secondary">{details(mac, hasCompanies)}</span>
                    </th>
                    <td className={mac.has_problem ? "problem" : mac.is_on ? undefined : "secondary"}>{mac.state}</td>
                    <td className="wide">{mac.person}</td>
                    <td className="wide">{mac.place}</td>
                    {hasCompanies && <td className="wide">{mac.company}</td>}
                    <td className="wide">{mac.os_version}</td>
                    <td className="wide">{mac.deriba_version}</td>
                    <td className="wide">{ago(mac.last_contact_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {rows.length < found.length && (
            <button type="button" className="button" onClick={() => setAllRows(true)}>
              Show all {found.length} Macs
            </button>
          )}
        </>
      )}
    </>
  );
}

/** Narrow screens show these details below the name. */
function details(mac: Mac, hasCompanies: boolean): string {
  const report = mac.is_on ? "" : `last report ${ago(mac.last_contact_at)}`;
  return [mac.person, mac.place, hasCompanies && mac.company, `macOS ${mac.os_version}`, `Deriba ${mac.deriba_version}`, report].filter(Boolean).join(", ");
}

function save(text: string, name: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}
