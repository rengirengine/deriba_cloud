/** All functions use the time zone of the company, like the texts of the server. */

const written = (moment: string | Date, zone: string, locale: string, parts?: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat(locale, { ...parts, timeZone: zone }).format(new Date(moment));

/** Such as 07:05. */
export const clock = (moment: string | Date, zone: string) => written(moment, zone, "en-GB", { hour: "2-digit", minute: "2-digit" });

/** Such as 2026-12-24, the Swedish date format. */
export const dayOf = (moment: string | Date, zone: string) => written(moment, zone, "sv-SE");

/** "Today", "Yesterday", "Tomorrow" or a date, which includes the year if it is not the current one. */
export function dayName(day: string, zone: string, now = new Date()): string {
  const today = dayOf(now, zone);
  const days = (Date.parse(day) - Date.parse(today)) / 86_400_000;
  const near = { "-1": "Yesterday", 0: "Today", 1: "Tomorrow" }[days];
  const isThisYear = day.slice(0, 4) === today.slice(0, 4);
  return near ?? written(day, "UTC", "en-US", { month: "short", day: "numeric", year: isThisYear ? undefined : "numeric" });
}

/** Such as "January 26, 2027". */
export const longDay = (moment: string, zone: string) => written(moment, zone, "en-US", { dateStyle: "long" });

/** Such as "Today 07:05". */
export const dayAndClock = (moment: string | Date, zone: string, now?: Date) => `${dayName(dayOf(moment, zone), zone, now)} ${clock(moment, zone)}`;

/** Such as "Dec 24 11:00 to 12:00", or "Dec 24 11:00 to Dec 26 12:00". */
export function span(start: string, end: string, zone: string, now?: Date): string {
  const isOneDay = dayOf(start, zone) === dayOf(end, zone);
  return `${dayAndClock(start, zone, now)} to ${isOneDay ? clock(end, zone) : dayAndClock(end, zone, now)}`;
}

export function ago(moment: string, now = Date.now()): string {
  const minutes = Math.max(0, Math.round((now - Date.parse(moment)) / 60_000));
  if (minutes < 2) return "Now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 48 * 60) return `${Math.round(minutes / 60)} h ago`;
  return `${Math.round(minutes / 60 / 24)} days ago`;
}
