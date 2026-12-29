import { ago, clock, dayAndClock, dayName, span } from "../times";

const now = new Date("2026-12-26T23:30:00Z");

test("the same moment has another time and another day in each zone", () => {
  expect(clock("2026-12-24T14:12:00Z", "Europe/Berlin")).toBe("15:12");
  expect(clock("2026-12-24T14:12:00Z", "America/New_York")).toBe("09:12");
  expect(clock("2026-12-24T23:05:00Z", "Europe/Berlin")).toBe("00:05");
  expect(dayAndClock("2026-12-26T22:45:00Z", "Europe/Berlin", now)).toBe("Yesterday 23:45");
  expect(dayAndClock("2026-12-26T22:45:00Z", "Pacific/Auckland", now)).toBe("Today 11:45");
});

test("the day of a home does not move with the time zone", () => {
  expect(dayName("2026-12-27", "Europe/Berlin", now)).toBe("Today");
  expect(dayName("2026-12-26", "Europe/Berlin", now)).toBe("Yesterday");
  expect(dayName("2026-12-28", "Europe/Berlin", now)).toBe("Tomorrow");
  expect(dayName("2026-12-20", "Pacific/Auckland", now)).toBe("Dec 20");
  expect(dayName("2026-12-20", "America/Los_Angeles", now)).toBe("Dec 20");
});

test("dates of other years include the year", () => {
  expect(dayName("2025-12-27", "Europe/Berlin", now)).toBe("Dec 27, 2025");
  expect(dayName("2027-01-02", "Europe/Berlin", now)).toBe("Jan 2, 2027");
});

test("a problem of two days does not look like one hour", () => {
  expect(span("2026-12-24T10:00:00Z", "2026-12-26T11:00:00Z", "Europe/Berlin", new Date("2026-12-30T12:00:00Z"))).toBe("Dec 24 11:00 to Dec 26 12:00");
  expect(span("2026-12-24T10:00:00Z", "2026-12-24T11:00:00Z", "Europe/Berlin", now)).toBe("Dec 24 11:00 to 12:00");
});

test("the age of a report", () => {
  const now = Date.parse("2026-12-27T12:00:00Z");
  expect(ago("2026-12-27T11:59:30Z", now)).toBe("Now");
  expect(ago("2026-12-27T11:15:00Z", now)).toBe("45 min ago");
  expect(ago("2026-12-26T12:00:00Z", now)).toBe("24 h ago");
  expect(ago("2026-12-20T12:00:00Z", now)).toBe("7 days ago");
});
