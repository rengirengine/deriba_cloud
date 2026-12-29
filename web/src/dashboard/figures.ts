import type { Line } from "./api";
import { dayAndClock, dayName, dayOf } from "./times";

export type Measure = "lost" | "milliseconds";

const rounded = (value: number) => (value < 10 ? Math.round(value * 10) / 10 : Math.round(value));
export const written = (value: number, measure: Measure) => `${rounded(value)}${measure === "lost" ? "%" : " ms"}`;
export const moment = (seconds: number) => new Date(seconds * 1000);

/** The router comes first, because its problems affect all other targets. */
export const inOrder = (lines: Line[]) =>
  lines.toSorted((one, other) => Number(other.target === "Router") - Number(one.target === "Router") || one.target.localeCompare(other.target));

/** The measurements between two times, in seconds since 1970. */
export function between({ target, at, lost, milliseconds }: Line, from: number, to: number): Line {
  const isInside = (_: unknown, index: number) => at[index]! >= from && at[index]! <= to;
  return { target, at: at.filter(isInside), lost: lost.filter(isInside), milliseconds: milliseconds.filter(isInside) };
}

const average = (values: number[]) => values.reduce((sum, value) => sum + value, 0) / values.length;

/** The graph in words, such as "2% on average, up to 20% (Today 14:05)". */
export function summary(line: Line, measure: Measure, zone: string): string {
  const known = line[measure].flatMap((value, index) => (value === null ? [] : [{ value, at: line.at[index]! }]));
  if (known.length === 0) return line.at.length === 0 ? "not measured" : "all pings were lost";
  const worst = known.reduce((one, other) => (other.value > one.value ? other : one));
  const usual = written(average(known.map(({ value }) => value)), measure);
  if (measure === "lost" && worst.value === 0) return "none";
  return `${usual} on average, up to ${written(worst.value, measure)} (${dayAndClock(moment(worst.at), zone)})`;
}

const HOUR = 3600;

/** The averages of all targets per hour, or per day for long periods. */
export function tableOf(lines: Line[], zone: string, isLong: boolean) {
  const rows = new Map<string, { time: string; at: number; values: Record<Measure, number[]>[] }>();
  // Formatting dates is slow, so each hour is formatted once.
  const hours = new Map<number, string>();
  lines.forEach((line, column) =>
    line.at.forEach((at, index) => {
      const hour = Math.floor(at / HOUR);
      if (!hours.has(hour)) hours.set(hour, isLong ? dayOf(moment(hour * HOUR), zone) : String(hour));
      const key = hours.get(hour)!;
      let row = rows.get(key);
      if (!row) {
        const start = moment(hour * HOUR);
        const time = isLong ? dayName(key, zone) : dayAndClock(start, zone);
        row = { time, at, values: lines.map(() => ({ lost: [], milliseconds: [] })) };
        rows.set(key, row);
      }
      row.values[column]!.lost.push(line.lost[index]!);
      const milliseconds = line.milliseconds[index];
      if (milliseconds != null) row.values[column]!.milliseconds.push(milliseconds);
    }),
  );
  return [...rows.values()]
    .toSorted((one, other) => other.at - one.at)
    .map(({ time, values }) => ({
      time,
      cells: values.flatMap((value) =>
        (["lost", "milliseconds"] as const).map((measure) => (value[measure].length > 0 ? written(average(value[measure]), measure) : "")),
      ),
    }));
}
