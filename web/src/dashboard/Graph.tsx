import { useEffect, useRef, useState } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import { type Measure, moment, written } from "./figures";
import { dayAndClock } from "./times";

const HEIGHT = 130;

/** The labels of the time axis: the smallest step in seconds, the format, and additions for the first label of a year or day. */
const TIMES: uPlot.Axis.Values = [
  [3600 * 24 * 365, "{YYYY}", null, null, null, null, null, null, 1],
  [3600 * 24 * 28, "{MMM}", "\n{YYYY}", null, null, null, null, null, 1],
  [3600 * 24, "{MMM} {D}", "\n{YYYY}", null, null, null, null, null, 1],
  [60, "{HH}:{mm}", "\n{MMM} {D}", null, "\n{MMM} {D}", null, null, null, 1],
];

interface GraphProps {
  title: string;
  /** The graph in words. */
  summary: string;
  measure: Measure;
  at: number[];
  values: (number | null)[];
  from: number;
  to: number;
  /** The top of the value axis, which is the same for all targets. */
  top: number;
  zone: string;
}

/** One measure of one target. The pointer selects the same time in all graphs. */
export function Graph({ title, summary, measure, at, values, from, to, top, zone }: GraphProps) {
  const place = useRef<HTMLDivElement>(null);
  const plot = useRef<uPlot>(null);
  const shown = useRef({ data: [at, values] as uPlot.AlignedData, from, to, top });
  const [index, setIndex] = useState<number | null>(null);

  // This effect must come first, because the next one draws the data that it stores.
  useEffect(() => {
    shown.current = { data: [at, values], from, to, top };
    plot.current?.setData(shown.current.data);
  }, [at, values, from, to, top]);

  useEffect(() => {
    const element = place.current!;
    const draw = () => {
      plot.current?.destroy();
      const text = { stroke: colorOf(element, "--text"), font: "13px Arial, Helvetica, sans-serif" };
      const grid = { stroke: colorOf(element, "--line"), width: 1 };
      plot.current = new uPlot(
        {
          width: element.clientWidth,
          height: HEIGHT,
          legend: { show: false },
          tzDate: (seconds) => uPlot.tzDate(moment(seconds), zone),
          cursor: { sync: { key: "mac" }, y: false, drag: { setScale: false, x: false }, points: { size: 8 } },
          scales: { x: { range: () => [shown.current.from, shown.current.to] }, y: { range: () => [0, shown.current.top] } },
          axes: [
            { ...text, grid: { show: false }, ticks: { show: false }, values: TIMES },
            { ...text, grid, ticks: { show: false }, size: 52, splits: () => [0, shown.current.top / 2, shown.current.top] },
          ],
          series: [{}, { stroke: colorOf(element, "--action"), width: 2, points: { show: false }, gaps }],
          hooks: { setCursor: [(self) => setIndex(self.cursor.idx ?? null)] },
        },
        shown.current.data,
        element,
      );
    };
    draw();
    const size = new ResizeObserver(() => plot.current?.setSize({ width: element.clientWidth, height: HEIGHT }));
    size.observe(element);
    const theme = matchMedia("(prefers-color-scheme: dark)");
    theme.addEventListener("change", draw);
    return () => {
      size.disconnect();
      theme.removeEventListener("change", draw);
      plot.current?.destroy();
      plot.current = null;
    };
  }, [zone]);

  const time = index === null ? undefined : at[index];
  const value = index === null ? undefined : values[index];
  return (
    <figure>
      <figcaption>
        <span className={time === undefined ? undefined : "covered"}>
          {title}: {summary}
        </span>
        {time !== undefined && (
          <span aria-hidden="true">
            {title}: {value == null ? "all pings were lost" : written(value, measure)} ({dayAndClock(moment(time), zone)})
          </span>
        )}
      </figcaption>
      <div ref={place} aria-hidden="true" />
    </figure>
  );
}

/** A canvas cannot use CSS variables. */
function colorOf(element: HTMLElement, name: string): string {
  element.style.color = `var(${name})`;
  return getComputedStyle(element).color;
}

/** Interrupts the line where measurements are missing, for example while the Mac was asleep. */
function gaps(plot: uPlot, series: number, from: number, to: number): uPlot.Series.Gaps {
  const times = plot.data[0];
  const values = plot.data[series]!;
  const longest = Math.min(...times.slice(1).map((time, index) => time - times[index]!), 3600) * 2.5;
  const found: uPlot.Series.Gaps = [];
  let last: number | undefined;
  for (let index = from; index <= to; index++) {
    if (values[index] == null) continue;
    if (last !== undefined && times[index]! - times[last]! > longest) {
      found.push([Math.round(plot.valToPos(times[last]!, "x", true)), Math.round(plot.valToPos(times[index]!, "x", true))]);
    }
    last = index;
  }
  return found;
}
