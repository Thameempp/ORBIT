import { useEffect, useRef, useState } from "react";
import {
  CalendarDays,
  Check,
  CheckCheck,
  CircleAlert,
  LoaderCircle,
  Mail,
  Search,
} from "lucide-react";
import { DateTime } from "luxon";
import { DEFAULT_ZONE } from "./time";
import type { VoiceActivity, VoiceResultItem } from "./voice-activity";
import { ConnectionRepairResults } from "./ConnectionRepair";

function StreamingText({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\s+)/).map((word, index) =>
        /^\s+$/.test(word) ? (
          word
        ) : (
          <span
            className="voice-activity-word"
            key={`${index}:${word}`}
            style={{ animationDelay: `${Math.min(index, 16) * 18}ms` }}
          >
            {word}
          </span>
        ),
      )}
    </>
  );
}

function activityLabel(item: VoiceActivity) {
  if (item.kind === "connection") {
    if (item.status === "running") return "Checking and repairing connections…";
    return item.status === "succeeded"
      ? "Connection repair results"
      : "Connection check not completed";
  }
  const kind =
    item.kind === "github"
      ? "GitHub item"
      : item.kind === "task_list"
        ? "Task list"
        : item.kind === "event"
          ? "Calendar event"
          : item.kind[0].toUpperCase() + item.kind.slice(1);
  const reading = ["list", "read", "search"].includes(item.action);
  if (reading) {
    const plural =
      item.kind === "github"
        ? "GitHub items"
        : item.kind === "event"
          ? "events"
          : `${item.kind}s`;
    if (item.action === "search") {
      const searchKind = item.kind === "github" ? "repository" : item.kind;
      const searchPlural = item.kind === "github" ? "repositories" : plural;
      if (item.status === "failed" || item.status === "uncertain")
        return `Couldn’t complete ${searchKind} search`;
      if (item.status === "running") return `Searching your ${searchPlural}…`;
      const count = item.result?.count;
      return count === undefined
        ? `${searchKind === "repository" ? "Repository" : kind} search results`
        : count === 0
          ? item.result?.search_complete === false
            ? "Search incomplete"
            : `No matching ${searchPlural}`
          : `${count} matching ${count === 1 ? searchKind : searchPlural}`;
    }
    if (item.status === "failed" || item.status === "uncertain")
      return `Couldn’t load ${item.action === "read" ? kind.toLowerCase() : plural}`;
    if (item.status === "running")
      return item.action === "read"
        ? `Reading ${kind.toLowerCase()}…`
        : item.kind === "email"
          ? "Checking email…"
          : item.kind === "event"
            ? "Checking your calendar…"
            : `Finding ${plural}…`;
    if (item.action === "read") return `${kind} details`;
    const count = item.result?.count;
    return count === undefined
      ? `${kind} results`
      : count === 0
        ? item.kind === "task" && item.result?.scope
          ? `No tasks in ${item.result.scope}`
          : `No ${plural} found`
        : `${count} ${count === 1 ? (item.kind === "github" ? kind : kind.toLowerCase()) : plural} found`;
  }
  if (item.status === "failed" || item.status === "uncertain")
    return `${kind} not confirmed`;
  if (item.kind === "task_list")
    return item.status === "running"
      ? "Preparing task list…"
      : item.result?.created
        ? "Task list created"
        : "Task list ready";
  if (
    item.action === "move" &&
    item.status === "succeeded" &&
    item.result?.already_in_list
  )
    return "Task already in list";
  const verbs: Record<string, [string, string]> = {
    create: ["Creating", "created"],
    update: ["Updating", "updated"],
    complete: ["Completing", "completed"],
    snooze: ["Rescheduling", "rescheduled"],
    cancel: ["Canceling", "canceled"],
    send: ["Sending", "sent"],
    draft: ["Drafting", "drafted"],
    move: ["Moving", "moved"],
  };
  const [working, done] = verbs[item.action];
  return item.status === "running"
    ? `${working} ${kind.toLowerCase()}…`
    : `${kind} ${item.kind === "task" && item.action === "create" ? "added" : done}`;
}

function whenText(
  item: VoiceResultItem,
  kind: VoiceActivity["kind"],
  zone = DEFAULT_ZONE,
) {
  if (!item.when) return "";
  const start = DateTime.fromISO(item.when, { zone }).setZone(zone);
  if (!start.isValid) return "";
  if (item.date_only)
    return start.toFormat("d LLL") + (kind === "event" ? " · All day" : "");
  const end = item.ends_at
    ? DateTime.fromISO(item.ends_at, { zone }).setZone(zone)
    : null;
  return (
    start.toFormat("d LLL, h:mm a") +
    (end?.isValid
      ? ` – ${end.toFormat(start.hasSame(end, "day") ? "h:mm a" : "d LLL, h:mm a")}`
      : "")
  );
}

function ResultItems({ activity }: { activity: VoiceActivity }) {
  const result = activity.result;
  if (!result) return null;
  return (
    <>
      {result.connections && (
        <ConnectionRepairResults connections={result.connections} />
      )}
      {result.search_complete === false && (
        <small className="voice-result-coverage">
          Search coverage is incomplete. Narrow the account or keywords to check
          further.
        </small>
      )}
      {result.query && (
        <p className="voice-result-query">
          Search: <StreamingText text={result.query} />
        </p>
      )}
      {result.scope && (
        <small className="voice-result-scope">{result.scope}</small>
      )}
      {result.recipient && (
        <small className="voice-result-recipient">To: {result.recipient}</small>
      )}
      {!!result.items?.length && (
        <ul
          className="voice-result-list"
          aria-label={`${activity.kind === "event" ? "Calendar" : activity.kind} results`}
        >
          {result.items.map((item, index) => {
            const when = whenText(item, activity.kind, result.timezone);
            return (
              <li
                key={`${index}:${item.title}`}
                className={`voice-result-item${item.completed ? " is-completed" : ""}`}
              >
                {item.match_type && (
                  <small className="voice-result-match">
                    {
                      {
                        exact: "Exact name",
                        keyword: "Matching keywords",
                        partial: "Partial name",
                        similar: "Similar spelling",
                        related: "Related keywords",
                      }[item.match_type]
                    }
                  </small>
                )}
                {item.unread && (
                  <span className="voice-result-unread">Unread</span>
                )}
                <p className="voice-result-title">
                  <StreamingText text={item.title} />
                </p>
                {(item.subtitle || when) && (
                  <p className="voice-result-meta">
                    {item.subtitle}
                    {item.subtitle && when ? " · " : ""}
                    {when}
                  </p>
                )}
                {item.preview && !result.body && (
                  <p className="voice-result-preview">
                    <StreamingText text={item.preview} />
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {result.body && (
        <p className="voice-result-body">
          <StreamingText text={result.body} />
        </p>
      )}
      {result.body_truncated && (
        <small>Message shortened. Ask Orbit to continue reading.</small>
      )}
      {result.items && result.has_more && (
        <small className="voice-result-more">
          {result.count !== undefined && result.count > result.items.length
            ? `Showing ${result.items.length} of ${result.count} results. `
            : ""}
          More results available.
        </small>
      )}
    </>
  );
}

export default function VoiceActivities({ items }: { items: VoiceActivity[] }) {
  const list = useRef<HTMLOListElement>(null);
  const follow = useRef(true);
  const [autoHidden, setAutoHidden] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    setAutoHidden(false);
    if (
      !items.length ||
      items
        .slice(-6)
        .some(
          (item) =>
            item.kind === "connection" &&
            (item.status === "running" ||
              item.result?.connections?.some(
                (connection) => connection.action,
              )),
        )
    )
      return;
    const timer = window.setTimeout(() => setAutoHidden(true), 8000);
    return () => window.clearTimeout(timer);
  }, [items]);
  useEffect(() => {
    if (!items.length) {
      follow.current = true;
    }
    if (list.current && follow.current)
      list.current.scrollTop = list.current.scrollHeight;
    setScrolled((list.current?.scrollTop || 0) > 1);
  }, [items, autoHidden]);
  if (!items.length || autoHidden) return null;
  const visible = items.slice(-6);
  return (
    <aside className="voice-activities" aria-label="Orbit activity">
      <div className="voice-activities-header">
        <span className="voice-activities-heading">ORBIT ACTIVITY</span>
      </div>
      <ol
        ref={list}
        className={scrolled ? "is-scrolled" : undefined}
        aria-label="Recent session activity"
        aria-live="polite"
        aria-relevant="additions text"
        onScroll={() => {
          const element = list.current;
          if (element) {
            setScrolled(element.scrollTop > 1);
            follow.current =
              element.scrollHeight - element.scrollTop - element.clientHeight <
              40;
          }
        }}
      >
        {visible.map((item) => {
          const reading = ["list", "read", "search"].includes(item.action);
          const hasResults =
            item.status === "succeeded" && !!item.result?.items?.length;
          const ResultIcon =
            item.kind === "email"
              ? Mail
              : item.kind === "event"
                ? CalendarDays
                : item.kind === "task"
                  ? CheckCheck
                  : Search;
          return (
            <li
              key={item.id}
              className={`voice-activity is-${item.status}${reading ? " is-query" : ""}${hasResults ? " has-results" : ""}`}
            >
              <div className="voice-activity-status">
                <span className="voice-activity-icon" aria-hidden="true">
                  {item.status === "running" ? (
                    <LoaderCircle size={17} />
                  ) : item.status === "succeeded" ? (
                    reading ? (
                      <ResultIcon size={17} />
                    ) : (
                      <Check size={17} />
                    )
                  ) : (
                    <CircleAlert size={17} />
                  )}
                </span>
                <p className="voice-activity-label">
                  <StreamingText text={activityLabel(item)} />
                </p>
              </div>
              <div className="voice-activity-content">
                {item.title &&
                  !hasResults &&
                  !(
                    reading &&
                    item.status === "succeeded" &&
                    item.result?.items
                  ) && (
                    <p className="voice-activity-title">
                      <StreamingText text={item.title} />
                    </p>
                  )}
                {item.status === "succeeded" && <ResultItems activity={item} />}
                {(item.status === "failed" || item.status === "uncertain") && (
                  <small>
                    {reading
                      ? "Ask Orbit to try this lookup again."
                      : "Ask Orbit to check this change."}
                  </small>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </aside>
  );
}
