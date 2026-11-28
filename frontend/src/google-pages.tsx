import { useState } from "react";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  ArrowUpRight,
  CalendarDays,
  Check,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Inbox as InboxIcon,
  MapPin,
  Plus,
  RefreshCw,
  Search,
} from "lucide-react";
import { api, post, qs } from "./api";
import {
  Button,
  Empty,
  ErrorBox,
  IconButton,
  SectionHeader,
  Skeleton,
} from "./components";
import { navigate, useDebounce, useGoogle, useWorkspace } from "./hooks";
import {
  dateIn,
  displayTime,
  initials,
  nowIn,
  relativeTime,
  shortName,
} from "./time";
import type { CalendarEvent, EmailPage, Task, TaskList } from "./types";
import { useUI } from "./ui";

function GoogleGate({
  children,
  service,
}: {
  children: React.ReactNode;
  service: string;
}) {
  const google = useGoogle();
  if (google.isPending) return <Skeleton />;
  if (google.error)
    return <ErrorBox error={google.error} retry={() => google.refetch()} />;
  if (!google.data?.connected && !google.data?.services?.[service]?.connected)
    return (
      <section className="panel">
        <Empty
          icon={<InboxIcon size={25} />}
          title="Bring your day into Orbit"
          text="Connect Google to see your emails, tasks and calendar in one place."
          action={
            <Button onClick={() => navigate("connections")}>
              Connect Google
              <ArrowUpRight size={16} />
            </Button>
          }
        />
      </section>
    );
  return children;
}
export function Inbox() {
  return (
    <GoogleGate service="gmail">
      <InboxContent />
    </GoogleGate>
  );
}
function InboxContent() {
  const ui = useUI();
  const zone = useWorkspace().data?.timezone;
  const [search, setSearch] = useState("");
  const query = useDebounce(search);
  const emails = useInfiniteQuery({
    queryKey: ["emails", query],
    initialPageParam: "",
    queryFn: ({ pageParam }) =>
      api<EmailPage>(
        `/google/emails${qs({ query: query || "in:inbox", limit: 20, page_token: pageParam })}`,
      ),
    getNextPageParam: (last) => last.next_page_token || undefined,
    refetchInterval: 30000,
  });
  const messages = emails.data?.pages.flatMap((page) => page.messages) || [];
  return (
    <>
      <SectionHeader
        eyebrow="THE CONVERSATION CONTINUES"
        title="Your inbox, in focus."
        text="A little less noise. A little more room for what matters."
        action={
          <Button onClick={() => ui.open({ kind: "compose" })}>
            <Plus size={17} />
            Compose email
          </Button>
        }
      />
      <div className="toolbar">
        <div className="tabs">
          <span className="active static-tab">
            <InboxIcon size={15} />
            Inbox
          </span>
        </div>
        <div className="toolbar-actions">
          <label className="search-field">
            <Search size={16} />
            <input
              aria-label="Search Gmail"
              placeholder="Search mail…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
          <IconButton
            label="Refresh inbox"
            onClick={() => emails.refetch()}
            disabled={emails.isFetching}
          >
            <RefreshCw size={17} className={emails.isFetching ? "spin" : ""} />
          </IconButton>
        </div>
      </div>
      <section className="panel inbox-panel">
        {emails.error && (
          <ErrorBox error={emails.error} retry={() => emails.refetch()} />
        )}
        {emails.isPending ? (
          <Skeleton rows={7} />
        ) : messages.length ? (
          <>
            {messages.map((message) => (
              <button
                className={`email-row ${message.labels?.includes("UNREAD") ? "unread" : ""}`}
                key={message.id}
                onClick={() => ui.open({ kind: "email", item: message })}
              >
                <span className="avatar sender-avatar">
                  {initials(shortName(message.from))}
                </span>
                <span className="email-sender">
                  {shortName(message.from)}
                  <small>
                    {message.labels?.includes("UNREAD") && (
                      <span className="unread-dot" />
                    )}
                    Gmail
                  </small>
                </span>
                <span className="email-preview">
                  <strong>{message.subject || "(No subject)"}</strong>
                  <span>{message.snippet}</span>
                </span>
                <time>{relativeTime(message.date, zone)}</time>
                <ArrowUpRight size={16} />
              </button>
            ))}
            {emails.hasNextPage && (
              <div className="load-more">
                <Button
                  variant="secondary"
                  busy={emails.isFetchingNextPage}
                  onClick={() => emails.fetchNextPage()}
                >
                  Load more emails
                </Button>
              </div>
            )}
          </>
        ) : (
          !emails.error && (
            <Empty
              icon={<InboxIcon size={26} />}
              title={query ? "Nothing matched that search" : "A quiet inbox"}
              text={
                query
                  ? "Try a name, subject or Gmail search like is:unread."
                  : "New messages will appear here. Enjoy a little quiet."
              }
            />
          )
        )}
      </section>
      <p className="page-footnote">
        Search supports Gmail filters like from:, is:unread and newer_than:7d.
      </p>
    </>
  );
}

export function Tasks() {
  return (
    <GoogleGate service="tasks">
      <TasksContent />
    </GoogleGate>
  );
}
function TasksContent() {
  const ui = useUI();
  const client = useQueryClient();
  const [listId, setListId] = useState("");
  const [completed, setCompleted] = useState(false);
  const lists = useQuery({
    queryKey: ["task-lists"],
    queryFn: () => api<{ task_lists: TaskList[] }>("/google/task-lists"),
  });
  const query = useInfiniteQuery({
    queryKey: ["tasks", listId, completed],
    initialPageParam: "",
    queryFn: ({ pageParam }) =>
      api<{ tasks: Task[]; next_page_token?: string }>(
        `/google/tasks${qs({ task_list_id: listId, show_completed: completed, limit: 20, page_token: pageParam })}`,
      ),
    getNextPageParam: (last) => last.next_page_token || undefined,
    refetchInterval: 30000,
  });
  const complete = useMutation({
    mutationFn: (task: Task) =>
      post(
        `/google/tasks/${task.id}/complete${qs({ task_list_id: listId })}`,
        {},
      ),
    onSuccess: () => {
      client.invalidateQueries();
      ui.notify("Task completed in Google Tasks.");
    },
  });
  const tasks = query.data?.pages.flatMap((page) => page.tasks) || [];
  return (
    <>
      <SectionHeader
        eyebrow="SMALL STEPS. REAL PROGRESS."
        title="One thing at a time."
        text="Your Google Tasks, with a little space to think."
        action={
          <Button onClick={() => ui.open({ kind: "task", listId })}>
            <Plus size={17} />
            New task
          </Button>
        }
      />
      <div className="toolbar">
        <label className="list-select">
          <CheckCheck size={18} />
          <select
            aria-label="Task list"
            value={listId}
            onChange={(e) => setListId(e.target.value)}
          >
            <option value="">Default task list</option>
            {lists.data?.task_lists.map((list) => (
              <option key={list.id} value={list.id}>
                {list.title}
              </option>
            ))}
          </select>
        </label>
        <label className="checkbox-label">
          <input
            type="checkbox"
            checked={completed}
            onChange={(e) => setCompleted(e.target.checked)}
          />
          Show completed
        </label>
      </div>
      <ErrorBox error={lists.error} />
      <ErrorBox error={complete.error} />
      <section className="panel">
        {query.isPending ? (
          <Skeleton rows={6} />
        ) : query.error ? (
          <ErrorBox error={query.error} retry={() => query.refetch()} />
        ) : tasks.length ? (
          <>
            {tasks.map((task) => (
              <div
                className={`task-row ${task.status === "completed" ? "is-done" : ""}`}
                key={task.id}
              >
                <button
                  className={`check-circle ${task.status === "completed" ? "checked" : ""}`}
                  aria-label={`Complete ${task.title}`}
                  disabled={task.status === "completed" || complete.isPending}
                  onClick={() => complete.mutate(task)}
                >
                  {task.status === "completed" && <Check size={13} />}
                </button>
                <button
                  className="row-main"
                  onClick={() => ui.open({ kind: "task", item: task, listId })}
                >
                  <span className="row-title">{task.title}</span>
                  {task.notes && (
                    <span className="row-subtitle task-notes">
                      {task.notes}
                    </span>
                  )}
                </button>
                {task.due && (
                  <span className="task-due">
                    <CalendarDays size={14} />
                    {dateIn(task.due.slice(0, 10)).toFormat("d LLL")}
                  </span>
                )}
                <IconButton
                  label={`Edit ${task.title}`}
                  onClick={() => ui.open({ kind: "task", item: task, listId })}
                >
                  <ArrowUpRight size={17} />
                </IconButton>
              </div>
            ))}
            {query.hasNextPage && (
              <div className="load-more">
                <Button
                  variant="secondary"
                  busy={query.isFetchingNextPage}
                  onClick={() => query.fetchNextPage()}
                >
                  Load more tasks
                </Button>
              </div>
            )}
          </>
        ) : (
          <Empty
            icon={<CheckCheck size={26} />}
            title="A fresh page"
            text="Big plans start with one small task. Add yours here."
            action={
              <Button
                variant="secondary"
                onClick={() => ui.open({ kind: "task", listId })}
              >
                Add a task
              </Button>
            }
          />
        )}
      </section>
      <p className="page-footnote">
        Task due dates are dates only. For a phone call at an exact time, create
        a reminder.
      </p>
    </>
  );
}

export function Calendar() {
  return (
    <GoogleGate service="calendar">
      <CalendarContent />
    </GoogleGate>
  );
}
function CalendarContent() {
  const ui = useUI();
  const zone = useWorkspace().data?.timezone;
  const today = nowIn(zone);
  const [selectedDate, setSelectedDate] = useState(today.toISODate()!);
  const selected = dateIn(selectedDate, zone);
  const week = selected.startOf("week");
  const weekKey = week.toISODate();
  const query = useInfiniteQuery({
    queryKey: ["events", weekKey, zone],
    initialPageParam: "",
    queryFn: ({ pageParam }) =>
      api<{ events: CalendarEvent[]; next_page_token?: string }>(
        `/google/calendar/events${qs({ time_min: week.toISO(), time_max: week.plus({ weeks: 1 }).toISO(), limit: 20, page_token: pageParam })}`,
      ),
    getNextPageParam: (last) => last.next_page_token || undefined,
    refetchInterval: 30000,
  });
  const events = query.data?.pages.flatMap((page) => page.events) || [];
  const forDay = events.filter((event) => {
    const start = dateIn(event.start.dateTime || event.start.date!, zone);
    const end = dateIn(event.end.dateTime || event.end.date!, zone);
    return start < selected.plus({ days: 1 }) && end > selected;
  });
  return (
    <>
      <SectionHeader
        eyebrow="MAKE ROOM FOR YOUR DAY"
        title="A little more organized."
        text="Your Google Calendar, with time to catch your breath."
        action={
          <Button
            onClick={() => ui.open({ kind: "event", date: selectedDate })}
          >
            <Plus size={17} />
            New event
          </Button>
        }
      />
      <section className="panel calendar-panel">
        <div className="calendar-heading">
          <div>
            <h2>{selected.toFormat("LLLL yyyy")}</h2>
            <span>{zone || "Asia/Kolkata"}</span>
          </div>
          <div className="toolbar-actions">
            <Button
              variant="secondary"
              onClick={() => setSelectedDate(today.toISODate()!)}
            >
              Today
            </Button>
            <IconButton
              label="Previous week"
              onClick={() =>
                setSelectedDate(selected.minus({ weeks: 1 }).toISODate()!)
              }
            >
              <ChevronLeft size={18} />
            </IconButton>
            <IconButton
              label="Next week"
              onClick={() =>
                setSelectedDate(selected.plus({ weeks: 1 }).toISODate()!)
              }
            >
              <ChevronRight size={18} />
            </IconButton>
          </div>
        </div>
        <div className="week-strip">
          {Array.from({ length: 7 }, (_, index) => {
            const day = week.plus({ days: index });
            const iso = day.toISODate()!;
            const hasEvents = events.some(
              (event) =>
                (event.start.dateTime
                  ? dateIn(event.start.dateTime, zone).toISODate()
                  : event.start.date) === iso,
            );
            return (
              <button
                key={iso}
                className={`${selectedDate === iso ? "selected" : ""} ${iso === today.toISODate() ? "today" : ""}`}
                onClick={() => setSelectedDate(iso)}
                aria-pressed={selectedDate === iso}
              >
                <span>{day.toFormat("ccc")}</span>
                <strong>{day.day}</strong>
                <i className={hasEvents ? "has-events" : ""} />
              </button>
            );
          })}
        </div>
        <div className="agenda-heading">
          <h3>
            {selected.hasSame(today, "day")
              ? "Today’s plans"
              : selected.toFormat("cccc, d LLLL")}
          </h3>
          <span>
            {forDay.length} event{forDay.length === 1 ? "" : "s"}
            {query.hasNextPage ? " loaded" : ""}
          </span>
        </div>
        {query.isPending ? (
          <Skeleton rows={4} />
        ) : query.error ? (
          <ErrorBox error={query.error} retry={() => query.refetch()} />
        ) : forDay.length ? (
          <div className="agenda">
            {forDay.map((event) => (
              <button
                className="agenda-event"
                key={event.id}
                onClick={() => ui.open({ kind: "event", item: event })}
              >
                <div className="agenda-time">
                  {event.start.date
                    ? "All day"
                    : displayTime(event.start.dateTime!, zone)}
                  <small>
                    {event.end.dateTime &&
                      displayTime(event.end.dateTime, zone)}
                  </small>
                </div>
                <span className="agenda-line" />
                <div className="flex-1">
                  <h3>{event.summary || "Untitled event"}</h3>
                  {event.location ? (
                    <p>
                      <MapPin size={13} />
                      {event.location}
                    </p>
                  ) : (
                    <p>Google Calendar</p>
                  )}
                </div>
                <ArrowUpRight size={17} />
              </button>
            ))}
          </div>
        ) : (
          <Empty
            icon={<CalendarDays size={25} />}
            title="A little space in your day"
            text="Nothing on your calendar for this day. Make time for something good."
            action={
              <Button
                variant="secondary"
                onClick={() => ui.open({ kind: "event", date: selectedDate })}
              >
                Add an event
              </Button>
            }
          />
        )}
        {query.hasNextPage && (
          <div className="load-more">
            <Button
              variant="secondary"
              busy={query.isFetchingNextPage}
              onClick={() => query.fetchNextPage()}
            >
              Load more events this week
            </Button>
          </div>
        )}
      </section>
    </>
  );
}
