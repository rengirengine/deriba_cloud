"use client";

import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import type { Outcome } from "./api";
import { useClick } from "./useClick";

export const Problem = ({ children }: { children: string }) => (
  <p role="alert" className="problem">
    {children}
  </p>
);

interface WaitingProps {
  problem: string;
  /** Omit it if a second attempt cannot succeed. */
  onTryAgain?: () => unknown;
}

/** The content of a page until its first document arrives. */
export function Waiting({ problem, onTryAgain }: WaitingProps) {
  const { isSending, click } = useClick();
  if (!problem) return <p>Loading</p>;
  return (
    <>
      {/* The alert appears again after each attempt, so that screen readers announce it. */}
      {isSending ? <p role="status">Loading</p> : <Problem>{problem}</Problem>}
      {onTryAgain && (
        <button type="button" className="button main" aria-disabled={isSending} onClick={() => click(async () => onTryAgain())}>
          Try again
        </button>
      )}
    </>
  );
}

/** Screen readers announce changes only in a status element that already exists. With data-live-announcer, react-aria
 * does not make the element inert while a dialog is open. */
export const Status = ({ children }: { children: ReactNode }) => (
  <span role="status" data-live-announcer="true">
    {children}
  </span>
);

/** The result of the last request. */
export const Result = ({ outcome }: { outcome: Outcome }) => (
  <>
    <p role="status" data-live-announcer="true">
      {!outcome.isProblem && outcome.text}
    </p>
    {outcome.isProblem && <Problem>{outcome.text}</Problem>}
  </>
);

/** If the browser denies access to the clipboard, the text appears so that people can select it. */
export function CopyButton({ label, text, isMain = false }: { label: string; text: string; isMain?: boolean }) {
  const [said, setSaid] = useState("");

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setSaid("Copied.");
    } catch {
      setSaid(
        `Deriba could not copy the text because your browser does not allow access to the clipboard. Select and copy the text yourself: ${text}`,
      );
    }
  }

  return (
    <>
      <button type="button" className={isMain ? "button main" : "button"} onClick={copy}>
        {label}
      </button>
      <span role="status">{said}</span>
    </>
  );
}

/** A part of a page with its heading. */
export function Section({ title, id, children }: { title: string; id?: string; children: ReactNode }) {
  const heading = useId();
  const section = useRef<HTMLElement>(null);
  // The section appears after the page has loaded, so the browser has neither scrolled to it nor moved the focus.
  useEffect(() => {
    if (!id || location.hash !== `#${id}`) return;
    section.current!.scrollIntoView();
    // Another company can be selected while the address still contains the section. The focus then stays in the list.
    if (document.activeElement === document.body) section.current!.focus({ preventScroll: true });
  }, [id]);
  return (
    <section ref={section} id={id} tabIndex={id ? -1 : undefined} className="flow" aria-labelledby={heading}>
      <h2 id={heading}>{title}</h2>
      {children}
    </section>
  );
}

/** Names the time zone of the displayed times if the reader has a different one. */
export function ZoneNote({ zones }: { zones: string[] }) {
  const others = [...new Set(zones)];
  if (others.every((zone) => zone === Intl.DateTimeFormat().resolvedOptions().timeZone)) return null;
  const names = new Intl.ListFormat("en-GB").format(others.map((zone) => zone.replaceAll("_", " ")));
  return (
    <p className="secondary">
      {others.length === 1
        ? `All times on this page refer to the time zone ${names}.`
        : `The times on this page refer to the time zones of your companies, ${names}.`}
    </p>
  );
}
