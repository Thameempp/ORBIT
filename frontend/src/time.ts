import { DateTime } from "luxon";

export const DEFAULT_ZONE = "Asia/Kolkata";
export const nowIn = (zone = DEFAULT_ZONE) => DateTime.now().setZone(zone);
export const dateIn = (value: string, zone = DEFAULT_ZONE) =>
  DateTime.fromISO(value, { zone }).setZone(zone);
export const displayDate = (value: string, zone = DEFAULT_ZONE) =>
  dateIn(value, zone).toFormat("d LLL, h:mm a");
export const displayTime = (value: string, zone = DEFAULT_ZONE) =>
  dateIn(value, zone).toFormat("h:mm a");
export const inputTime = (value: string, zone = DEFAULT_ZONE) =>
  dateIn(value, zone).toFormat("yyyy-MM-dd'T'HH:mm");
export function toOffsetISO(value: string, zone = DEFAULT_ZONE) {
  const date = DateTime.fromISO(value, { zone });
  if (!date.isValid) throw new Error("Choose a valid date and time.");
  return date.toISO({ suppressMilliseconds: true })!;
}
export function relativeTime(value: number | string, zone = DEFAULT_ZONE) {
  let date =
    typeof value === "number"
      ? DateTime.fromSeconds(value).setZone(zone)
      : dateIn(value, zone);
  if (!date.isValid && typeof value === "string")
    date = DateTime.fromRFC2822(value).setZone(zone);
  return date.toRelative({ base: nowIn(zone) }) || "Date unavailable";
}
export const duration = (seconds?: number) =>
  seconds === undefined ? "—" : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
export const shortName = (from: string) =>
  from
    .replace(/<[^>]+>/g, "")
    .replaceAll('"', "")
    .trim() || from;
export const initials = (name: string) =>
  name
    .trim()
    .split(/[\s@._-]+/)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase() || "O";
export const sourceName = (source: string) =>
  ({
    new_email: "Gmail",
    new_task: "Google Tasks",
    task_due: "Google Tasks",
    calendar_due: "Calendar",
    manual_reminder: "Personal",
  })[source] || "Personal";
