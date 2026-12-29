import { useMemo, useState } from "react";
import type { Line, OneMac } from "./api";
import { Graph } from "./Graph";
import { between, inOrder, type Measure, summary, tableOf } from "./figures";
import { ZoneNote } from "./parts";

const RANGES = [
  { hours: 3, label: "3 hours" },
  { hours: 24, label: "1 day" },
  { hours: 24 * 7, label: "7 days" },
  { hours: 24 * 30, label: "30 days" },
  { hours: 24 * 365, label: "1 year" },
];
/** The server stores measurements for two years. */
const MOST_HOURS = 2 * 24 * 365;

const TITLES: Record<Measure, string> = { lost: "Packet loss", milliseconds: "Round-trip time" };

/** The selected period: its length, and how many periods of this length lie between its end and now. */
interface Period {
  hours: number;
  back: number;
}

/** The server expects the number of hours before now. */
export const hoursOf = ({ hours, back }: Period) => hours * (back + 1);

interface MeasurementsProps {
  mac: OneMac;
  /** Whether the document still contains the previous period. */
  isOld: boolean;
  problem: string;
  readAt: number;
  period: Period;
  onPeriod: (period: Period) => void;
}

export function Measurements({ mac, isOld, problem, readAt, period, onPeriod }: MeasurementsProps) {
  const { hours, back } = period;
  const to = Math.round(readAt / 1000) - back * hours * 3600;
  const from = to - hours * 3600;
  const lines = useMemo(() => inOrder(mac.lines).map((line) => between(line, from, to)), [mac.lines, from, to]);
  const isFirst = hoursOf(period) + hours > MOST_HOURS;
  const isLast = back === 0;
  const isEmpty = lines.every((line) => line.at.length === 0);
  // Math.max() cannot receive all values of a year as arguments.
  const longest = lines.reduce((most, line) => line.milliseconds.reduce<number>((one, other) => Math.max(one, other ?? 0), most), 10);
  const tops = { lost: 100, milliseconds: roundTop(longest) };
  return (
    <>
      <div className="toolbar">
        <div className="segments" role="group" aria-label="Period">
          {RANGES.map((range) => (
            <button
              key={range.hours}
              type="button"
              aria-pressed={range.hours === hours}
              onClick={() => onPeriod({ hours: range.hours, back: 0 })}
            >
              {range.label}
            </button>
          ))}
        </div>
        <button type="button" className="button" aria-disabled={isFirst} onClick={() => !isFirst && onPeriod({ hours, back: back + 1 })}>
          Earlier
        </button>
        <button type="button" className="button" aria-disabled={isLast} onClick={() => !isLast && onPeriod({ hours, back: back - 1 })}>
          Later
        </button>
        <a className="button" href={`/api/macs/${mac.id}/export?hours=${hoursOf(period)}`}>
          Export as CSV
        </a>
      </div>
      {isOld ? (
        <p role={problem ? "alert" : "status"} className={problem ? "problem" : undefined}>
          {problem || "Loading"}
        </p>
      ) : isEmpty ? (
        <p>
          Deriba did not receive any measurements from this Mac for this period. The Mac was probably asleep, turned off, outside of your
          offices or not connected to your company yet.
        </p>
      ) : (
        <>
          {lines.map((line) => (
            <div key={line.target}>
              <h3>{line.target}</h3>
              <div className="graphs">
                {(["lost", "milliseconds"] as const).map((measure) => (
                  <Graph
                    key={measure}
                    title={TITLES[measure]}
                    summary={summary(line, measure, mac.zone)}
                    measure={measure}
                    at={line.at}
                    values={line[measure]}
                    from={from}
                    to={to}
                    top={tops[measure]}
                    zone={mac.zone}
                  />
                ))}
              </div>
            </div>
          ))}
          <ZoneNote zones={[mac.zone]} />
          <Table lines={lines} zone={mac.zone} isLong={hours > 24} />
        </>
      )}
    </>
  );
}

/** Rounds up to a simple number for the top of the axis. */
function roundTop(value: number): number {
  const power = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 3, 4, 6, 8, 10].map((step) => step * power).find((step) => step >= value)!;
}

function Table({ lines, zone, isLong }: { lines: Line[]; zone: string; isLong: boolean }) {
  const [isOpen, setOpen] = useState(false);
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Show the {isLong ? "daily" : "hourly"} averages as a table</summary>
      {isOpen && (
        <div className="scrolls" role="region" aria-label="Measurements as a table" tabIndex={0}>
          <table>
            <thead>
              <tr>
                <th scope="col">{isLong ? "Day" : "Hour"}</th>
                {lines.flatMap(({ target }) => [
                  <th key={`${target}-lost`} scope="col">{`${target}, packet loss`}</th>,
                  <th key={`${target}-time`} scope="col">{`${target}, round-trip time`}</th>,
                ])}
              </tr>
            </thead>
            <tbody>
              {/* Two hours have the same name in the night in which the clock is set back. */}
              {tableOf(lines, zone, isLong).map(({ time, cells }, row) => (
                <tr key={row}>
                  <th scope="row">{time}</th>
                  {cells.map((cell, column) => (
                    <td key={column}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  );
}
