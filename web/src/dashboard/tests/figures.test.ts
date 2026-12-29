import type { Line } from "../api";
import { between, inOrder, summary, tableOf } from "../figures";

const NINE = Date.parse("2026-12-20T09:00:00Z") / 1000;
const line = (values: Partial<Line> = {}): Line => ({
  target: "Google", at: [NINE, NINE + 60, NINE + 3600], lost: [0, 40, 2], milliseconds: [18, null, 20], ...values,
});

test("the router comes first, and the others have the order of their names", () => {
  expect(inOrder(["Google", "Cloudflare", "Router"].map((target) => line({ target }))).map(({ target }) => target)).toEqual(["Router", "Cloudflare", "Google"]);
});

test("a sentence says what a graph shows", () => {
  expect(summary(line(), "lost", "Europe/Berlin")).toBe("14% on average, up to 40% (Dec 20 10:01)");
  expect(summary(line(), "milliseconds", "Europe/Berlin")).toBe("19 ms on average, up to 20 ms (Dec 20 11:00)");
  expect(summary(line({ lost: [0, 0, 0] }), "lost", "UTC")).toBe("none");
  expect(summary(line({ milliseconds: [null, null, null] }), "milliseconds", "UTC")).toBe("all pings were lost");
  expect(summary(line({ at: [], lost: [], milliseconds: [] }), "lost", "UTC")).toBe("not measured");
});

test("only the measurements of the selected time count", () => {
  expect(between(line(), NINE + 60, NINE + 60)).toEqual({ target: "Google", at: [NINE + 60], lost: [40], milliseconds: [null] });
});

test("the table has a row for each hour, or for each day of a longer time", () => {
  const router = line({ target: "Router", at: [NINE], lost: [0], milliseconds: [2] });
  expect(tableOf([router, line()], "Europe/Berlin", false)).toEqual([
    { time: "Dec 20 11:00", cells: ["", "", "2%", "20 ms"] },
    { time: "Dec 20 10:00", cells: ["0%", "2 ms", "20%", "18 ms"] },
  ]);
  expect(tableOf([line()], "Europe/Berlin", true)).toEqual([{ time: "Dec 20", cells: ["14%", "19 ms"] }]);
  const twoYears = line({ at: [NINE - 365 * 86_400, NINE], lost: [100, 0], milliseconds: [null, 18] });
  expect(tableOf([twoYears], "Europe/Berlin", true).map(({ time }) => time)).toEqual(["Dec 20", "Dec 20, 2025"]);
});
