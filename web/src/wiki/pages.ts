import pages from "./pages.json";

/** A piece of text with one style or one link. */
export interface Span {
  text: string;
  is_code?: boolean;
  is_strong?: boolean;
  /** Another page of the wiki. An anchor without a page belongs to the same page. */
  page?: string;
  anchor?: string;
  url?: string;
}

export type Block =
  | { kind: "heading"; level: 2 | 3; id: string; text: Span[] }
  | { kind: "paragraph" | "quote"; text: Span[] }
  | { kind: "list"; items: Span[][]; is_ordered?: boolean }
  | { kind: "table"; rows: Span[][][] }
  | { kind: "code"; code: string };

export interface Page {
  name: string;
  title: string;
  summary: string;
  section: string;
  blocks: Block[];
}

/** `make wiki` in deriba_cli writes pages.json from the Markdown files in its folder wiki. */
export const PAGES = pages as unknown as Page[];

/** The sections in their order, beginning with the first ones. */
export function sectionsOf(pages: Page[], first: string[] = []): [string, Page[]][] {
  const names = [...new Set([...first, ...pages.map(({ section }) => section)])];
  return names.map((name) => [name, pages.filter(({ section }) => section === name)]);
}

export function textOf(page: Page): string {
  const spans = page.blocks.flatMap((block) => {
    if (block.kind === "code") return [{ text: block.code }];
    if (block.kind === "list") return block.items.flat();
    return block.kind === "table" ? block.rows.flat(2) : block.text;
  });
  return [page.title, page.summary, ...spans.map(({ text }) => text)].join(" ");
}
