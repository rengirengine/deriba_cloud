"use client";

import { useState } from "react";
import { PAGES, sectionsOf, textOf } from "./pages";
import styles from "./wiki.module.css";

interface WikiListProps {
  /** The address of this list, such as /help/. */
  base: string;
  /** The sections at the top. */
  first?: string[];
}

const TEXTS = new Map(PAGES.map((page) => [page.name, textOf(page).toLowerCase()]));

/** All pages with a search field, which searches the complete text of the pages. */
export function WikiList({ base, first }: WikiListProps) {
  const [query, setQuery] = useState("");
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const found = PAGES.filter(({ name }) => words.every((word) => TEXTS.get(name)!.includes(word)));
  return (
    <>
      <h1>Help</h1>
      <div className={styles.search}>
        <label htmlFor="search">Search the help pages</label>
        <input id="search" type="search" value={query} onChange={(event) => setQuery(event.target.value)} />
        <p role="status">
          {words.length > 0 && (found.length === 0 ? "None of the help pages contain all of these words." : `${found.length} of ${PAGES.length} help pages`)}
        </p>
      </div>
      <div className={styles.list}>
        {sectionsOf(found, words.length === 0 ? first : []).map(([section, pages]) => (
          <section key={section} aria-label={section}>
            <h2>{section}</h2>
            <ul className={styles.links}>
              {pages.map(({ name, title, summary }) => (
                <li key={name}>
                  <a href={`${base}${name}/`}>{title}</a>
                  <p>{summary}</p>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </>
  );
}
