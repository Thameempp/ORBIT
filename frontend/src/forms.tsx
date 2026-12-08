import {
  cloneElement,
  isValidElement,
  useId,
  useRef,
  useState,
  type FormEvent,
  type ReactElement,
} from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell,
  CalendarDays,
  Check,
  Clock3,
  History,
  Phone,
  Send,
  FileText,
  ExternalLink,
} from "lucide-react";
import { api, ApiError, createCallIntent, patch, post } from "./api";
import { Badge, Button, ErrorBox, Modal, Spinner } from "./components";
import { useWorkspace, navigate } from "./hooks";
import {
  dateIn,
  displayDate,
  duration,
  inputTime,
  nowIn,
  relativeTime,
  toOffsetISO,
} from "./time";
import type {
  CalendarEvent,
  Call,
  Email,
  Reminder,
  Task,
  TaskList,
} from "./types";
import { useUI } from "./ui";
import VoiceSphere from "./VoiceSphere";

function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: React.ReactNode;
  hint?: string;
}) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {isValidElement(children)
        ? cloneElement(
            children as ReactElement<{
              id: string;
              "aria-describedby"?: string;
            }>,
            { id, "aria-describedby": hint ? `${id}-hint` : undefined },
          )
        : children}
      {hint && <small id={`${id}-hint`}>{hint}</small>}
    </div>
  );
}
function Footer({ children }: { children: React.ReactNode }) {
  return <div className="form-footer">{children}</div>;
}
function useSaved() {
  const client = useQueryClient();
  const ui = useUI();
  return (message: string, close = true) => {
    client.invalidateQueries();
    ui.notify(message);
    if (close) ui.open(null);
  };
}

export function ReminderForm({
  item,
  close,
}: {
  item?: Reminder;
  close: () => void;
}) {
  const { data: workspace } = useWorkspace();
  const zone = workspace?.timezone;
  const saved = useSaved();
  const [record, setRecord] = useState(item);
  const [title, setTitle] = useState(item?.title || "");
  const [notes, setNotes] = useState(item?.notes || "");
  const [syncGoogle, setSyncGoogle] = useState(false);
  const linkedTask = !!record?.source_reference?.task_id;
  const linkedGoogle = linkedTask || !!record?.source_reference?.event_id;
  const [when, setWhen] = useState(
    inputTime(item?.remind_at || nowIn(zone).plus({ hours: 1 }).toISO()!, zone),
  );
  const [tab, setTab] = useState("details");
  const history = useQuery({
    queryKey: ["history", record?.id],
    queryFn: () =>
      api<{
        history: {
          id: number;
          action: string;
          created_at: string;
          after: { remind_at?: string };
        }[];
      }>(`/reminders/${record!.id}/history`),
    enabled: !!record && tab === "history",
  });
  const mutation = useMutation({
    mutationFn: async (action: string) => {
      if (action === "save") {
        const payload = {
          title: title.trim(),
          notes,
          ...(!record || when !== inputTime(record.remind_at, zone)
            ? { remind_at: toOffsetISO(when, zone) }
            : {}),
        };
        if (!title.trim()) throw new Error("Give your reminder a title.");
        return record
          ? patch<Reminder>(`/reminders/${record.id}`, {
              ...payload,
              expected_revision: record.revision,
              ...(syncGoogle ? { sync_google: true } : {}),
            })
          : post<Reminder>("/reminders", payload);
      }
      return post<Reminder>(`/reminders/${record!.id}/${action}`, {
        expected_revision: record!.revision,
        ...(action === "snooze" ? { minutes: 30 } : {}),
        ...(syncGoogle &&
        (action === "snooze" || (action === "complete" && linkedTask))
          ? { sync_google: true }
          : {}),
      });
    },
    onSuccess: (data, action) =>
      saved(
        data.google_sync === "pending"
          ? "Saved in Orbit. Google sync is queued."
          : data.existing_call_may_continue
            ? "New schedule saved. The current call may continue."
            : {
                save: record ? "Reminder updated." : "Reminder created.",
                snooze: "Reminder moved to 30 minutes from now.",
                complete: "Reminder completed.",
                cancel: "Reminder canceled.",
              }[action] || "Saved.",
      ),
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    mutation.mutate("save");
  };
  const reload = async () => {
    if (!record) return;
    const latest = await api<Reminder>(`/reminders/${record.id}`);
    setRecord(latest);
    setTitle(latest.title);
    setNotes(latest.notes);
    setWhen(inputTime(latest.remind_at, zone));
    mutation.reset();
  };
  return (
    <Modal
      title={record ? "A little reminder" : "What should I remind you about?"}
      subtitle={
        record
          ? "Make it work around your day."
          : "Set a time. Orbit will give you a call."
      }
      onClose={close}
    >
      {record && (
        <div className="modal-tabs">
          <button
            className={tab === "details" ? "active" : ""}
            onClick={() => setTab("details")}
          >
            <Bell size={15} />
            Details
          </button>
          <button
            className={tab === "history" ? "active" : ""}
            onClick={() => setTab("history")}
          >
            <History size={15} />
            Activity
          </button>
          <Badge status={record.status} />
        </div>
      )}
      {tab === "history" ? (
        <div className="history-list">
          {history.isPending ? (
            <Spinner />
          ) : history.error ? (
            <ErrorBox error={history.error} />
          ) : (
            history.data?.history.map((entry) => (
              <div className="history-row" key={entry.id}>
                <span className="history-point" />
                <div>
                  <strong>{entry.action.replaceAll("_", " ")}</strong>
                  <p>
                    {displayDate(entry.created_at, zone)}
                    {entry.after?.remind_at && (
                      <>
                        {" "}
                        · Moved to {displayDate(entry.after.remind_at, zone)}
                      </>
                    )}
                  </p>
                </div>
              </div>
            ))
          )}
        </div>
      ) : (
        <form onSubmit={submit}>
          <Field label="Reminder">
            <input
              autoFocus
              required
              maxLength={200}
              placeholder="e.g. Finish the project proposal"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </Field>
          {linkedGoogle && (
            <>
              <label className="form-note">
                <input
                  type="checkbox"
                  checked={syncGoogle}
                  onChange={(e) => setSyncGoogle(e.target.checked)}
                />
                {linkedTask
                  ? " Also update the linked Google task"
                  : " Also update the linked Google Calendar event"}
              </label>
              {record?.google_sync === "pending" && (
                <p className="form-note">Google sync is queued.</p>
              )}
              {record?.google_sync === "failed" && (
                <p className="form-note">
                  Google sync failed. Check the linked item before retrying.
                </p>
              )}
              {record?.google_sync === "synced" && (
                <p className="form-note">Last edit synced to Google.</p>
              )}
            </>
          )}
          <Field
            label="When"
            hint={`Your time zone: ${zone || "Asia/Kolkata"}`}
          >
            <input
              required
              type="datetime-local"
              value={when}
              onChange={(e) => setWhen(e.target.value)}
            />
          </Field>
          <Field label="Notes · optional">
            <textarea
              rows={3}
              maxLength={8192}
              placeholder="Anything you’d like Orbit to know…"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </Field>
          {record && ["in_call", "connecting"].includes(record.status) && (
            <p className="form-note">
              A call may already be underway. Changing the time schedules a
              follow-up.
            </p>
          )}
          <ErrorBox error={mutation.error} />
          {mutation.error instanceof ApiError &&
            mutation.error.status === 409 && (
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  reload().catch((error) => saved(error.message, false));
                }}
              >
                Reload latest version
              </Button>
            )}
          <Footer>
            <Button type="button" variant="secondary" onClick={close}>
              Keep as is
            </Button>
            <Button type="submit" busy={mutation.isPending}>
              <Check size={16} />
              {record ? "Save changes" : "Create reminder"}
            </Button>
          </Footer>
          {record &&
            !["completed", "canceled", "uncertain"].includes(record.status) && (
              <div className="reminder-actions">
                <button
                  type="button"
                  disabled={mutation.isPending}
                  onClick={() => mutation.mutate("snooze")}
                >
                  <Clock3 size={14} />
                  Snooze 30 min
                </button>
                <button
                  type="button"
                  disabled={mutation.isPending}
                  onClick={() => mutation.mutate("complete")}
                >
                  <Check size={14} />
                  Mark complete
                </button>
                <button
                  type="button"
                  className="danger-text"
                  disabled={mutation.isPending}
                  onClick={() => mutation.mutate("cancel")}
                >
                  Cancel reminder
                </button>
              </div>
            )}
        </form>
      )}
    </Modal>
  );
}

export function CallForm({ close }: { close: () => void }) {
  const { data: workspace } = useWorkspace();
  const ui = useUI();
  const client = useQueryClient();
  const [phone, setPhone] = useState(workspace?.owner_phone || "");
  const [greeting, setGreeting] = useState(
    "Hi, it's Orbit. Have you got a moment?",
  );
  const key = useRef(createCallIntent());
  const mutation = useMutation({
    mutationFn: () => {
      const payload = { phone_number: phone.trim(), greeting };
      if (!/^\+[1-9]\d{7,14}$/.test(payload.phone_number))
        throw new Error(
          "Enter a phone number with its country code, like +91…",
        );
      return post<Call>("/outbound-calls", payload, {
        "Idempotency-Key": key.current(payload),
      });
    },
    onSuccess: (call) => {
      client.invalidateQueries({ queryKey: ["calls"] });
      client.invalidateQueries({ queryKey: ["workspace"] });
      navigate("calls");
      ui.open({ kind: "call-detail", item: call });
      ui.notify("Call requested. Waiting for the voice worker to connect.");
    },
  });
  return (
    <Modal
      title="Let’s have a quick chat"
      subtitle="Orbit will call the number below."
      onClose={close}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          mutation.mutate();
        }}
      >
        <VoiceSphere state={mutation.isPending ? "connecting" : "idle"} />
        <Field
          label="Phone number"
          hint="Use a number verified on your calling account."
        >
          <input
            autoFocus
            required
            type="tel"
            placeholder="+91…"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
          />
        </Field>
        <details className="optional-details">
          <summary>Customize the opening</summary>
          <Field label="First words">
            <textarea
              rows={2}
              required
              maxLength={400}
              value={greeting}
              onChange={(e) => setGreeting(e.target.value)}
            />
          </Field>
        </details>
        <ErrorBox error={mutation.error} />
        <Footer>
          <Button variant="secondary" type="button" onClick={close}>
            Maybe later
          </Button>
          <Button type="submit" busy={mutation.isPending}>
            <Phone size={16} />
            Start call
          </Button>
        </Footer>
      </form>
    </Modal>
  );
}

export function CallDetail({ item, close }: { item: Call; close: () => void }) {
  const { data: workspace } = useWorkspace();
  const query = useQuery({
    queryKey: ["call", item.session_id],
    queryFn: () => api<Call>(`/outbound-calls/${item.session_id}`),
    initialData: item,
    refetchInterval: (q) =>
      ["connecting", "dialing", "active"].includes(q.state.data?.status || "")
        ? 2000
        : false,
  });
  const call = query.data;
  const active = ["connecting", "dialing", "active"].includes(call.status);
  return (
    <Modal
      title={item.title || "Your Orbit call"}
      subtitle={relativeTime(call.created_at, workspace?.timezone)}
      onClose={close}
    >
      <div className={`call-summary ${active ? "is-live" : ""}`}>
        <VoiceSphere state={call.status} />
        <Badge status={call.status} />
        <h3>
          {{
            connecting: "Connecting to Orbit…",
            dialing: "Your phone should ring shortly",
            active: "You’re connected",
            completed: "All wrapped up",
            failed: "The call couldn’t connect",
            unknown: "Call needs a check",
          }[call.status] || call.status}
        </h3>
        <p>
          {active
            ? "Status updates here automatically."
            : "You can close this window whenever you’re ready."}
        </p>
      </div>
      <ErrorBox
        error={query.error || (call.error ? new Error(call.error) : null)}
      />
      <div className="detail-pairs">
        <div>
          <span>Requested</span>
          <strong>
            {displayDate(
              new Date(call.created_at * 1000).toISOString(),
              workspace?.timezone,
            )}
          </strong>
        </div>
        <div>
          <span>Answered</span>
          <strong>
            {call.answered_at
              ? displayDate(
                  new Date(call.answered_at * 1000).toISOString(),
                  workspace?.timezone,
                )
              : "Not answered yet"}
          </strong>
        </div>
        {call.duration_seconds !== undefined && (
          <div>
            <span>Connected time</span>
            <strong>{duration(call.duration_seconds)}</strong>
          </div>
        )}
      </div>
      <p className="form-note">
        Say “okay thanks” or “bye” when you’re finished. Orbit says goodbye
        before ending the call.
      </p>
      <Footer>
        <Button variant="secondary" onClick={close}>
          Close
        </Button>
      </Footer>
    </Modal>
  );
}

export function EmailReader({
  item,
  close,
}: {
  item: Email;
  close: () => void;
}) {
  const query = useQuery({
    queryKey: ["email", item.id],
    queryFn: () => api<Email>(`/google/emails/${item.id}`),
  });
  const email = query.data || item;
  return (
    <Modal
      title={email.subject || "(No subject)"}
      subtitle={email.from}
      onClose={close}
      wide
    >
      <div className="email-meta">
        <span>To: {email.to}</span>
        <span>
          {email.date ? new Date(email.date).toLocaleString("en-IN") : ""}
        </span>
      </div>
      {query.isPending ? (
        <div className="loading-center">
          <Spinner />
        </div>
      ) : query.error ? (
        <ErrorBox error={query.error} retry={() => query.refetch()} />
      ) : (
        <div className="email-body">
          {email.body ||
            email.snippet ||
            "This message has no readable text body."}
        </div>
      )}
      {email.body_truncated && (
        <p className="form-note">This long message has been shortened.</p>
      )}
      <Footer>
        <a
          className="button secondary"
          href="https://mail.google.com/"
          target="_blank"
          rel="noreferrer"
        >
          Open Gmail
          <ExternalLink size={15} />
        </a>
        <Button onClick={close}>Done</Button>
      </Footer>
    </Modal>
  );
}

export function ComposeForm({ close }: { close: () => void }) {
  const saved = useSaved();
  const [to, setTo] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const mutation = useMutation({
    mutationFn: (action: "drafts" | "send") =>
      post(`/google/emails/${action}`, { to: to.trim(), subject, body }),
    onSuccess: (_, action) =>
      saved(action === "send" ? "Email sent." : "Draft saved to Gmail."),
  });
  return (
    <Modal
      title="A note from you"
      subtitle="Write an email or save it as a draft in Gmail."
      onClose={close}
      wide
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          mutation.mutate("send");
        }}
      >
        <Field label="To">
          <input
            type="email"
            autoFocus
            required
            placeholder="name@example.com"
            value={to}
            onChange={(e) => setTo(e.target.value)}
          />
        </Field>
        <Field label="Subject">
          <input
            required
            maxLength={998}
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            placeholder="What’s it about?"
          />
        </Field>
        <Field label="Message">
          <textarea
            required
            rows={8}
            maxLength={50000}
            value={body}
            onChange={(e) => setBody(e.target.value)}
            placeholder="Start writing…"
          />
        </Field>
        <ErrorBox error={mutation.error} />
        <Footer>
          <Button
            type="button"
            variant="secondary"
            disabled={!to || !subject || !body || mutation.isPending}
            onClick={() => mutation.mutate("drafts")}
          >
            <FileText size={15} />
            Save draft
          </Button>
          <Button type="submit" busy={mutation.isPending}>
            <Send size={15} />
            Send email
          </Button>
        </Footer>
      </form>
    </Modal>
  );
}

export function TaskForm({
  item,
  listId,
  close,
}: {
  item?: Task;
  listId?: string;
  close: () => void;
}) {
  const saved = useSaved();
  const [title, setTitle] = useState(item?.title || "");
  const [notes, setNotes] = useState(item?.notes || "");
  const [due, setDue] = useState(item?.due?.slice(0, 10) || "");
  const [selected, setSelected] = useState(listId || "");
  const lists = useQuery({
    queryKey: ["task-lists"],
    queryFn: () => api<{ task_lists: TaskList[] }>("/google/task-lists"),
  });
  const mutation = useMutation({
    mutationFn: () => {
      const path = `/google/tasks${item ? `/${item.id}` : ""}${selected ? `?task_list_id=${encodeURIComponent(selected)}` : ""}`;
      const body = JSON.stringify({
        title: title.trim(),
        notes,
        due_date: due || null,
      });
      return api(path, { method: item ? "PUT" : "POST", body });
    },
    onSuccess: () =>
      saved(item ? "Google task updated." : "Task added to Google Tasks."),
  });
  return (
    <Modal
      title={item ? "Make room for this task" : "One thing at a time"}
      subtitle="Saved directly to Google Tasks."
      onClose={close}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          mutation.mutate();
        }}
      >
        <Field label="Task">
          <input
            autoFocus
            required
            maxLength={1024}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="What needs doing?"
          />
        </Field>
        <div className="form-grid">
          <Field label="Due date · optional">
            <input
              type="date"
              value={due}
              onChange={(e) => setDue(e.target.value)}
            />
          </Field>
          <Field label="Task list">
            <select
              disabled={!!item}
              value={selected}
              onChange={(e) => setSelected(e.target.value)}
            >
              <option value="">Default list</option>
              {lists.data?.task_lists.map((list) => (
                <option key={list.id} value={list.id}>
                  {list.title}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <Field label="Notes · optional">
          <textarea
            rows={3}
            maxLength={8192}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </Field>
        <p className="form-note">
          Need a call at a specific time? Create a reminder as well.
        </p>
        <ErrorBox error={mutation.error} />
        <Footer>
          <Button type="button" variant="secondary" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" busy={mutation.isPending}>
            <Check size={16} />
            {item ? "Save changes" : "Add task"}
          </Button>
        </Footer>
      </form>
    </Modal>
  );
}

export function EventForm({
  item,
  date,
  close,
}: {
  item?: CalendarEvent;
  date?: string;
  close: () => void;
}) {
  const { data: workspace } = useWorkspace();
  const zone = workspace?.timezone;
  const saved = useSaved();
  const initialStart =
    item?.start.dateTime ||
    (item?.start.date
      ? `${item.start.date}T09:00`
      : date
        ? `${date}T09:00`
        : nowIn(zone).plus({ hours: 1 }).toISO()!);
  const [summary, setSummary] = useState(item?.summary || "");
  const [start, setStart] = useState(inputTime(initialStart, zone));
  const [end, setEnd] = useState(
    item?.end.dateTime
      ? inputTime(item.end.dateTime, zone)
      : dateIn(initialStart, zone)
          .plus({ hours: 1 })
          .toFormat("yyyy-MM-dd'T'HH:mm"),
  );
  const [description, setDescription] = useState(item?.description || "");
  const [location, setLocation] = useState(item?.location || "");
  const mutation = useMutation({
    mutationFn: () => {
      if (item?.start.date)
        throw new Error(
          "All-day events can be edited in Google Calendar. Create a timed event here instead.",
        );
      const body = {
        summary: summary.trim(),
        start: toOffsetISO(start, zone),
        end: toOffsetISO(end, zone),
        description,
        location,
      };
      if (dateIn(body.end) <= dateIn(body.start))
        throw new Error("The end time needs to be after the start time.");
      return api(`/google/calendar/events${item ? `/${item.id}` : ""}`, {
        method: item ? "PUT" : "POST",
        body: JSON.stringify(body),
      });
    },
    onSuccess: () =>
      saved(
        item ? "Calendar event updated." : "Added to your Google Calendar.",
      ),
  });
  return (
    <Modal
      title={item ? "A change of plans" : "Make time for it"}
      subtitle={`Your calendar · ${zone || "Asia/Kolkata"}`}
      onClose={close}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          mutation.mutate();
        }}
      >
        <Field label="Event">
          <input
            autoFocus
            required
            maxLength={1024}
            placeholder="e.g. Project catch-up"
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
          />
        </Field>
        <div className="form-grid">
          <Field label="Starts">
            <input
              type="datetime-local"
              required
              value={start}
              onChange={(e) => setStart(e.target.value)}
            />
          </Field>
          <Field label="Ends">
            <input
              type="datetime-local"
              required
              value={end}
              onChange={(e) => setEnd(e.target.value)}
            />
          </Field>
        </div>
        <Field label="Location · optional">
          <input
            value={location}
            onChange={(e) => setLocation(e.target.value)}
            maxLength={1024}
            placeholder="Add a place or a meeting link"
          />
        </Field>
        <Field label="Notes · optional">
          <textarea
            rows={3}
            value={description}
            maxLength={8192}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
        <p className="form-note">
          A personal event. No guests will be invited.
        </p>
        <ErrorBox error={mutation.error} />
        <Footer>
          <Button type="button" variant="secondary" onClick={close}>
            Cancel
          </Button>
          <Button
            type="submit"
            busy={mutation.isPending}
            disabled={!!item?.start.date}
          >
            <CalendarDays size={16} />
            {item ? "Save changes" : "Create event"}
          </Button>
        </Footer>
      </form>
    </Modal>
  );
}
