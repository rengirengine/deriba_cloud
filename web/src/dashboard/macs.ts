import type { Mac } from "./api";

const SEARCHED: (keyof Mac)[] = ["name", "person", "place", "state", "model", "os_version", "company"];

/** Whether all words appear in the data of the Mac. */
export function matches(mac: Mac, words: string): boolean {
  const text = SEARCHED.map((field) => mac[field]).join(" ").toLowerCase();
  return words
    .toLowerCase()
    .split(/\s+/)
    .every((word) => text.includes(word));
}

/** Rows with equal values keep the order of the server, which begins with problems and online Macs. */
export function sorted(macs: Mac[], field: keyof Mac, isDown: boolean): Mac[] {
  const compared = (one: Mac, other: Mac) =>
    String(one[field]).localeCompare(String(other[field]), undefined, { numeric: true, sensitivity: "base" });
  return macs.toSorted((one, other) => (isDown ? -1 : 1) * compared(one, other));
}

const COLUMNS: [string, keyof Mac][] = [
  ["Mac", "name"],
  ["User", "person"],
  ["Status", "state"],
  ["Office", "place"],
  ["Company", "company"],
  ["Model", "model"],
  ["macOS", "os_version"],
  ["Deriba", "deriba_version"],
  ["Last report", "last_contact_at"],
];

/** The table as CSV. The apostrophe prevents spreadsheets from running a name as a formula. The byte order mark lets
 * Excel display letters such as "ü" correctly. */
export function sheet(macs: Mac[]): string {
  const cell = (text: string) => `"${(/^[=+\-@\t\r]/.test(text) ? `'${text}` : text).replaceAll('"', '""')}"`;
  const rows = [COLUMNS.map(([title]) => title), ...macs.map((mac) => COLUMNS.map(([, field]) => String(mac[field])))];
  return `\uFEFF${rows.map((row) => row.map(cell).join(",")).join("\r\n")}`;
}
