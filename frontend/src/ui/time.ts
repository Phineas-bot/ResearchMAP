const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

const relative = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const dayMonth = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
});
const dayMonthYear = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
});
const exact = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

/** Design rule 2: relative times under a week ("2 hours ago"), then the date ("11 Sep"). */
export function formatWhen(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  const elapsed = now.getTime() - date.getTime();
  if (Math.abs(elapsed) < MINUTE) return "just now";
  if (elapsed > 0 && elapsed < HOUR) {
    return relative.format(-Math.floor(elapsed / MINUTE), "minute");
  }
  if (elapsed > 0 && elapsed < DAY) {
    return relative.format(-Math.floor(elapsed / HOUR), "hour");
  }
  if (elapsed > 0 && elapsed < 7 * DAY) {
    return relative.format(-Math.floor(elapsed / DAY), "day");
  }
  return date.getFullYear() === now.getFullYear()
    ? dayMonth.format(date)
    : dayMonthYear.format(date);
}

/** Full timestamp for history and audit views. */
export function formatExact(iso: string): string {
  return exact.format(new Date(iso));
}

/** Time of day greeting for the dashboard. */
export function greeting(now: Date = new Date()): string {
  const hour = now.getHours();
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

/** Whole days since a moment, for queues: "Today", "1 day", "4 days". */
export function formatWaiting(iso: string, now: Date = new Date()): string {
  const days = Math.max(
    0,
    Math.floor((now.getTime() - new Date(iso).getTime()) / DAY),
  );
  if (days === 0) return "Today";
  return days === 1 ? "1 day" : `${days} days`;
}
