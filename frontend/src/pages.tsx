import { useState } from "react";
import {
  useIsMutating,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  ArrowRight,
  ArrowUpRight,
  Bell,
  CalendarDays,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Headphones,
  Mail,
  Pause,
  Phone,
  Play,
  Plus,
  Search,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { api, post, qs } from "./api";
import {
  Badge,
  Button,
  Empty,
  ErrorBox,
  GoogleGlyph,
  IconButton,
  ReminderLine,
  SectionHeader,
  Skeleton,
} from "./components";
import { navigate, useDebounce, useGoogle, useWorkspace } from "./hooks";
import { dateIn, displayDate, duration, nowIn, relativeTime } from "./time";
import type { CallPage, Reminder, ReminderPage, Workspace } from "./types";
import { useUI } from "./ui";
import VoiceSphere from "./VoiceSphere";
import GitHubConnection from "./GitHubConnection";
import ConnectionRepair from "./ConnectionRepair";

export function useCompleteReminder() {
  const client = useQueryClient();
  const ui = useUI();
  return useMutation({
    mutationFn: (item: Reminder) =>
      post(`/reminders/${item.id}/complete`, {
        expected_revision: item.revision,
      }),
    onSuccess: () => {
      client.invalidateQueries();
      ui.notify("Reminder completed. One less thing on your mind.");
    },
    onError: (error) => ui.notify(error.message),
  });
}
function PanelHeading({
  title,
  count,
  page,
}: {
  title: string;
  count?: string;
  page?: "reminders" | "calls" | "calendar";
}) {
  return (
    <div className="panel-heading">
      <h2>
        {title}
        {count && <span className="count">{count}</span>}
      </h2>
      {page && (
        <button className="text-button" onClick={() => navigate(page)}>
          View all <ArrowRight size={14} />
        </button>
      )}
    </div>
  );
}

export function Overview() {
  const ui = useUI();
  const workspace = useWorkspace();
  const google = useGoogle();
  const complete = useCompleteReminder();
  const zone = workspace.data?.timezone;
  const today = nowIn(zone);
  const reminders = useQuery({
    queryKey: ["reminders", "overview"],
    queryFn: () => api<ReminderPage>("/reminders?status=scheduled&limit=5"),
    refetchInterval: 10000,
  });
  const openConversation = () => ui.open({ kind: "voice" });
  const counts = workspace.data?.reminder_counts;
  const connected = Object.values(google.data?.services || {}).filter(
    (service) => service.connected,
  ).length;
  return (
    <>
      <div className="overview-heading">
        <div>
          <span className="eyebrow">
            {today.toFormat("cccc, d LLLL")}{" "}
            <span className="index-divider">/</span> A clear start
          </span>
          <h1>
            Today, in focus<span className="heading-period">.</span>
          </h1>
          <p>A little less to remember. A little more room for you.</p>
        </div>
        <div className="overview-actions">
          <Button
            variant="secondary"
            onClick={() => ui.open({ kind: "reminder" })}
          >
            <Plus size={17} />
            New reminder
          </Button>
          <Button onClick={openConversation}>
            <Phone size={16} />
            Talk to Orbit
          </Button>
        </div>
      </div>
      <ErrorBox error={workspace.error} retry={() => workspace.refetch()} />
      <AutomationControl overview />
      <dl className="day-summary">
        <div>
          <dt>On your mind</dt>
          <dd>
            {counts?.scheduled ?? "—"}
            <span>upcoming</span>
          </dd>
        </div>
        <div>
          <dt>Conversations</dt>
          <dd>
            {workspace.data?.calls_today ?? "—"}
            <span>today</span>
          </dd>
        </div>
        <div>
          <dt>In sync</dt>
          <dd>
            {google.isPending || google.isError ? "—" : connected}
            <span>of 3 services</span>
          </dd>
        </div>
        <div className="summary-note">
          <span className="square-marker" />
          <p>
            Everything in its place.
            <br />
            One thing at a time.
          </p>
        </div>
      </dl>
      <div className="focus-grid">
        <div className="focus-main">
          <section className="focus-section">
            <PanelHeading
              title="Up next"
              count={reminders.data ? String(reminders.data.total) : undefined}
              page="reminders"
            />
            {reminders.isPending ? (
              <Skeleton />
            ) : reminders.error ? (
              <ErrorBox
                error={reminders.error}
                retry={() => reminders.refetch()}
              />
            ) : reminders.data?.reminders.length ? (
              reminders.data.reminders.map((item) => (
                <ReminderLine
                  key={item.id}
                  reminder={item}
                  time={displayDate(item.remind_at, zone)}
                  onClick={() => ui.open({ kind: "reminder", item })}
                  onComplete={() => complete.mutate(item)}
                />
              ))
            ) : (
              <Empty
                icon={<Bell size={25} />}
                title="Nothing to hold onto."
                text="Your schedule has some space. Add a reminder when you need one."
                action={
                  <Button
                    variant="secondary"
                    onClick={() => ui.open({ kind: "reminder" })}
                  >
                    <Plus size={15} />
                    Add a reminder
                  </Button>
                }
              />
            )}
          </section>
          <section className="focus-section recent-section">
            <PanelHeading title="Conversations" page="calls" />
            {workspace.isPending ? (
              <Skeleton rows={2} />
            ) : workspace.data?.recent_calls.length ? (
              <div className="compact-calls">
                {workspace.data.recent_calls.map((call) => (
                  <button
                    key={call.session_id}
                    className="compact-call"
                    onClick={() => ui.open({ kind: "call-detail", item: call })}
                  >
                    <span className="source-icon source-call">
                      <Phone size={16} />
                    </span>
                    <span className="flex-1">
                      <strong>{call.title || "Personal check-in"}</strong>
                      <small>{relativeTime(call.created_at, zone)}</small>
                    </span>
                    <Badge status={call.status} />
                    <ArrowUpRight size={16} />
                  </button>
                ))}
              </div>
            ) : (
              <div className="quiet-empty">
                <span>—</span>
                <p>No conversations yet.</p>
                <button
                  className="text-button"
                  onClick={() => ui.open({ kind: "call" })}
                >
                  Say hello <ArrowUpRight size={14} />
                </button>
              </div>
            )}
          </section>
        </div>
        <aside className="focus-side">
          <section
            className="voice-square voice-console"
            aria-labelledby="voice-heading"
          >
            <div className="voice-label">
              <span>YOUR PERSONAL ASSISTANT</span>
              <span className="voice-channel">LIVE VOICE</span>
            </div>
            <VoiceSphere />
            <h2 id="voice-heading">Let’s talk.</h2>
            <p className="voice-description">
              Catch up on your day.
              <br />
              Sort out what’s next.
            </p>
            <div className="voice-destination">
              <span className="voice-state-square" />
              <span>Microphone + speakers · English</span>
            </div>
            <Button onClick={openConversation}>
              Start conversation
              <ArrowUpRight size={17} />
            </Button>
            <p className="voice-hint">
              Talk here in your browser. End whenever you’re ready.
            </p>
          </section>
          <button
            className="connection-strip"
            onClick={() => navigate("connections")}
          >
            <GoogleGlyph />
            <span>
              <strong>Your connected space</strong>
              <small>
                {google.isPending
                  ? "Checking connection…"
                  : google.data?.connected
                    ? google.data.email_address || "Google connected"
                    : "Connect your Google account"}
              </small>
            </span>
            <ArrowUpRight size={16} />
          </button>
          <div className="private-note">
            <ShieldCheck size={14} />
            <span>Private by default. Yours to control.</span>
          </div>
        </aside>
      </div>
    </>
  );
}

export function Reminders() {
  const ui = useUI();
  const zone = useWorkspace().data?.timezone;
  const complete = useCompleteReminder();
  const [status, setStatus] = useState("scheduled");
  const [search, setSearch] = useState("");
  const query = useDebounce(search);
  const [offset, setOffset] = useState(0);
  const data = useQuery({
    queryKey: ["reminders", status, query, offset],
    queryFn: () =>
      api<ReminderPage>(
        `/reminders${qs({ status, query, offset, limit: 20 })}`,
      ),
    refetchInterval: 10000,
  });
  return (
    <>
      <SectionHeader
        eyebrow="A LITTLE PEACE OF MIND"
        title="Leave it with Orbit."
        text="Set it, move it, get it done. Your reminders work around you."
        action={
          <Button onClick={() => ui.open({ kind: "reminder" })}>
            <Plus size={17} />
            New reminder
          </Button>
        }
      />
      <div className="toolbar">
        <div className="tabs" aria-label="Filter reminders">
          {[
            ["scheduled", "Upcoming"],
            ["", "All reminders"],
            ["completed", "Completed"],
          ].map(([value, label]) => (
            <button
              key={value}
              className={status === value ? "active" : ""}
              onClick={() => {
                setStatus(value);
                setOffset(0);
              }}
            >
              {label}
            </button>
          ))}
        </div>
        <label className="search-field">
          <Search size={16} />
          <input
            aria-label="Search reminders"
            placeholder="Find a reminder…"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
          />
        </label>
      </div>
      <section className="panel reminder-panel">
        {data.isPending ? (
          <Skeleton rows={6} />
        ) : data.error ? (
          <ErrorBox error={data.error} retry={() => data.refetch()} />
        ) : data.data?.reminders.length ? (
          <>
            {data.data.reminders.map((item) => (
              <div className="full-reminder" key={item.id}>
                <ReminderLine
                  reminder={item}
                  time={displayDate(item.remind_at, zone)}
                  onClick={() => ui.open({ kind: "reminder", item })}
                  onComplete={() => complete.mutate(item)}
                />
                <Badge status={item.status} />
              </div>
            ))}
            <Pagination
              offset={offset}
              total={data.data.total}
              next={data.data.next_offset}
              onChange={setOffset}
            />
          </>
        ) : (
          <Empty
            icon={<Bell size={25} />}
            title={
              search
                ? "No reminders found"
                : status === "completed"
                  ? "Good things take a little time"
                  : "Space for what matters"
            }
            text={
              search
                ? "Try another word or browse all reminders."
                : "Create a reminder and Orbit will call when it’s time."
            }
            action={
              <Button
                variant="secondary"
                onClick={() => ui.open({ kind: "reminder" })}
              >
                Add a reminder
              </Button>
            }
          />
        )}
      </section>
    </>
  );
}
export function Pagination({
  offset,
  total,
  next,
  onChange,
}: {
  offset: number;
  total: number;
  next: number | null;
  onChange: (offset: number) => void;
}) {
  return (
    <div className="pagination">
      <span>
        {total
          ? `${offset + 1}–${Math.min(offset + 20, total)} of ${total}`
          : "0 results"}
      </span>
      <div>
        <IconButton
          label="Previous page"
          disabled={offset === 0}
          onClick={() => onChange(Math.max(0, offset - 20))}
        >
          <ChevronLeft size={17} />
        </IconButton>
        <IconButton
          label="Next page"
          disabled={next === null}
          onClick={() => next !== null && onChange(next)}
        >
          <ChevronRight size={17} />
        </IconButton>
      </div>
    </div>
  );
}
export function Calls() {
  const ui = useUI();
  const zone = useWorkspace().data?.timezone;
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: ["calls", offset],
    queryFn: () => api<CallPage>(`/outbound-calls?limit=20&offset=${offset}`),
    refetchInterval: 5000,
  });
  return (
    <>
      <SectionHeader
        eyebrow="A FAMILIAR VOICE"
        title="Every conversation, here."
        text="Your check-ins, friendly nudges and calls with Orbit."
        action={
          <Button onClick={() => ui.open({ kind: "call" })}>
            <Phone size={16} />
            Call me
          </Button>
        }
      />
      <section className="panel">
        {query.isPending ? (
          <Skeleton rows={6} />
        ) : query.error ? (
          <ErrorBox error={query.error} retry={() => query.refetch()} />
        ) : query.data?.calls.length ? (
          <>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Conversation</th>
                    <th>When</th>
                    <th>Duration</th>
                    <th>Status</th>
                    <th>
                      <span className="sr-only">Details</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.calls.map((call) => (
                    <tr key={call.session_id}>
                      <td>
                        <button
                          className="call-title"
                          onClick={() =>
                            ui.open({ kind: "call-detail", item: call })
                          }
                        >
                          <span className="source-icon source-call">
                            <Phone size={16} />
                          </span>
                          <span>
                            {call.title || "Personal check-in"}
                            <small>
                              {call.item_count
                                ? `${call.item_count} reminder${call.item_count === 1 ? "" : "s"}`
                                : "A moment with Orbit"}
                            </small>
                          </span>
                        </button>
                      </td>
                      <td>
                        {dateIn(
                          new Date(call.created_at * 1000).toISOString(),
                          zone,
                        ).toFormat("d LLL, h:mm a")}
                      </td>
                      <td className="muted">
                        {duration(call.duration_seconds)}
                      </td>
                      <td>
                        <Badge status={call.status} />
                      </td>
                      <td>
                        <IconButton
                          label="View call details"
                          onClick={() =>
                            ui.open({ kind: "call-detail", item: call })
                          }
                        >
                          <ArrowUpRight size={17} />
                        </IconButton>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              offset={offset}
              total={query.data.total}
              next={query.data.next_offset}
              onChange={setOffset}
            />
          </>
        ) : (
          <Empty
            icon={<Headphones size={27} />}
            title="Say hello to Orbit"
            text="Start a call to meet your assistant. Your conversation history will appear here."
            action={
              <Button onClick={() => ui.open({ kind: "call" })}>
                <Phone size={16} />
                Call me
              </Button>
            }
          />
        )}
      </section>
      <p className="page-footnote">
        <ShieldCheck size={15} />
        Call status is updated automatically. A requested call appears as
        connected only after you answer.
      </p>
    </>
  );
}

export function ConnectButton() {
  const google = useGoogle();
  const mutation = useMutation({
    mutationFn: () =>
      post<{ authorization_url: string }>("/google/oauth/start", {}),
    onSuccess: (data) => {
      window.location.assign(data.authorization_url);
    },
  });
  return (
    <>
      <Button
        variant={google.data?.connected ? "secondary" : "primary"}
        busy={mutation.isPending}
        onClick={() => mutation.mutate()}
      >
        <GoogleGlyph />
        {google.data?.connected ? "Reconnect Google" : "Connect Google"}
      </Button>
      <ErrorBox error={mutation.error} />
    </>
  );
}
export function Connections() {
  const google = useGoogle();
  return (
    <>
      <SectionHeader
        eyebrow="BETTER, TOGETHER"
        title="Everything in your orbit."
        text="Connect your everyday tools and let your assistant join the dots."
      />
      <section className="panel google-connection">
        <div className="google-account">
          <div className="large-google">
            <GoogleGlyph />
          </div>
          <div>
            <h2>Google Workspace</h2>
            <p>
              {google.data?.email_address ||
                "One connection. A more organized day."}
            </p>
          </div>
          <Badge
            status={google.data?.connected ? "connected" : "disconnected"}
          />
        </div>
        <ErrorBox error={google.error} retry={() => google.refetch()} />
        <div className="service-grid">
          {[
            {
              key: "gmail",
              title: "Gmail",
              text: "Read your inbox, write emails and hear about new messages.",
              icon: Mail,
              color: "peach",
            },
            {
              key: "tasks",
              title: "Google Tasks",
              text: "Keep track of to-dos and get a nudge before they slip away.",
              icon: CheckCheck,
              color: "blue",
            },
            {
              key: "calendar",
              title: "Google Calendar",
              text: "See your plans and get a reminder before it’s time to join.",
              icon: CalendarDays,
              color: "purple",
            },
          ].map((service) => (
            <div className="service-card" key={service.key}>
              <span className={`stat-icon ${service.color}`}>
                <service.icon size={21} />
              </span>
              <h3>{service.title}</h3>
              <p>{service.text}</p>
              {google.isPending ? (
                <span className="muted">Checking…</span>
              ) : (
                <Badge
                  status={
                    google.data?.services?.[service.key]?.connected
                      ? "connected"
                      : "disconnected"
                  }
                />
              )}
              {google.data?.services?.[service.key]?.error && (
                <p className="danger-text">
                  {google.data.services[service.key].error}
                </p>
              )}
            </div>
          ))}
        </div>
        <div className="connection-footer">
          <div>
            <h3>You choose what to share.</h3>
            <p>
              Google will ask you to approve access to your email, tasks and
              calendar.
            </p>
          </div>
          <ConnectButton />
        </div>
      </section>
      <GitHubConnection />
      <ConnectionRepair />
      <div className="connection-note">
        <ShieldCheck size={22} />
        <div>
          <h3>Private by design</h3>
          <p>
            Google credentials stay on your backend. Orbit only sends email when
            you choose Send, or explicitly ask your voice assistant.
          </p>
        </div>
      </div>
    </>
  );
}
export function AutomationControl({
  compact = false,
  overview = false,
}: {
  compact?: boolean;
  overview?: boolean;
}) {
  const workspace = useWorkspace();
  const client = useQueryClient();
  const ui = useUI();
  const auto = workspace.data?.automation;
  const saving = useIsMutating({ mutationKey: ["automation-pause"] }) > 0;
  const mutation = useMutation({
    mutationKey: ["automation-pause"],
    mutationFn: (paused: boolean) =>
      post<{ paused: boolean }>("/automation/pause", { paused }),
    onSuccess: (data) => {
      client.setQueryData<Workspace>(["workspace"], (previous) =>
        previous
          ? {
              ...previous,
              automation: { ...previous.automation, paused: data.paused },
            }
          : previous,
      );
      client.invalidateQueries({ queryKey: ["workspace"] });
      ui.notify(
        data.paused
          ? "Automatic calls are off for all items. A call already in progress may continue."
          : "Automatic calls are on for all items.",
      );
    },
    onError: (error) => ui.notify(error.message),
  });
  const active =
    auto?.enabled &&
    !auto?.paused &&
    auto?.heartbeat_recent &&
    auto?.google_authorized;
  if (overview) {
    const on = !!auto?.enabled && !auto.paused;
    return (
      <section
        className="overview-auto-calls"
        aria-labelledby="auto-calls-heading"
        aria-busy={saving}
      >
        <span className="auto-calls-icon" aria-hidden="true">
          <Phone size={18} />
        </span>
        <div className="auto-calls-copy">
          <h2 id="auto-calls-heading">Automatic calls</h2>
          <p id="auto-calls-description">
            Call me about new tasks, emails, calendar events and reminders.
          </p>
          {!auto?.enabled && auto && (
            <small>Automation is disabled in server settings.</small>
          )}
        </div>
        <div className="auto-calls-toggle">
          <span aria-hidden="true">{!auto ? "…" : on ? "On" : "Off"}</span>
          <button
            type="button"
            role="switch"
            className="auto-calls-switch"
            aria-label="Automatic outbound calls"
            aria-checked={on}
            aria-describedby="auto-calls-description"
            disabled={!auto?.enabled || saving}
            onClick={() => mutation.mutate(!auto?.paused)}
          >
            <span />
          </button>
        </div>
      </section>
    );
  }
  return (
    <div className={compact ? "automation-compact" : "automation-setting"}>
      <span className={`live-dot ${active ? "" : "inactive"}`} />
      <div>
        <strong>
          {!auto
            ? "Checking assistant…"
            : auto.paused
              ? "Assistant paused"
              : active
                ? "Assistant is on"
                : auto.enabled
                  ? "Assistant needs attention"
                  : "Assistant is off"}
        </strong>
        <small>
          {compact
            ? active
              ? "Keeping an eye on your day"
              : "Manage in settings"
            : "Automatic calls for new items and due reminders"}
        </small>
      </div>
      <IconButton
        label={
          auto?.paused ? "Resume automatic calls" : "Pause automatic calls"
        }
        disabled={!auto?.enabled || saving}
        onClick={() => mutation.mutate(!auto?.paused)}
      >
        {auto?.paused ? <Play size={15} /> : <Pause size={15} />}
      </IconButton>
    </div>
  );
}
const voiceTimingLabels = {
  endpoint_ms: "End of speech → turn committed",
  stt_final_ms: "End of speech → final transcript",
  llm_first_token_ms: "Model request → first output",
  tts_first_byte_ms: "Speech synthesis → first audio byte",
  first_audio_ms: "End of speech → first playback",
};

function VoiceLatency() {
  const query = useQuery({
    queryKey: ["voice-latency"],
    queryFn: ({ signal }) =>
      api<{
        turns: number;
        window: number;
        stages: Record<
          string,
          { count: number; p50: number | null; p95: number | null }
        >;
      }>("/voice/sessions/latency", { signal }),
    refetchInterval: 15000,
  });
  return (
    <section className="panel settings-panel" aria-label="Voice latency">
      <PanelHeading title="Voice latency" />
      <ErrorBox error={query.error} />
      {query.data &&
        (query.data.turns === 0 ? (
          <p className="form-note">
            Speak to Orbit to collect your first voice timings.
          </p>
        ) : (
          <>
            <p className="form-note">
              {query.data.turns} measured turns. Latest {query.data.window}{" "}
              kept.
            </p>
            <dl className="settings-list">
              {Object.entries(voiceTimingLabels).map(([stage, label]) => {
                const sample = query.data?.stages[stage];
                return (
                  <div key={stage}>
                    <dt>{label}</dt>
                    <dd>
                      {sample?.count
                        ? `p50 ${sample.p50} ms · p95 ${sample.p95} ms · ${sample.count} samples`
                        : "—"}
                    </dd>
                  </div>
                );
              })}
            </dl>
          </>
        ))}
    </section>
  );
}

export function Settings({ logout }: { logout: () => void }) {
  const workspace = useWorkspace();
  const data = workspace.data;
  const auto = data?.automation;
  return (
    <>
      <SectionHeader
        eyebrow="MAKE YOURSELF AT HOME"
        title="Your Orbit, your way."
        text="A clear view of how your assistant works."
      />
      <ErrorBox error={workspace.error} />
      <div className="settings-grid">
        <VoiceLatency />
        <section className="panel settings-panel">
          <PanelHeading title="Your assistant" />
          <AutomationControl />
          <dl className="settings-list">
            <div>
              <dt>Time zone</dt>
              <dd>{data?.timezone || "—"}</dd>
            </div>
            <div>
              <dt>Reminder phone</dt>
              <dd>{data?.owner_phone || "Not configured"}</dd>
            </div>
            <div>
              <dt>Checks for new items</dt>
              <dd>{auto ? `Every ${auto.poll_seconds} seconds` : "—"}</dd>
            </div>
            <div>
              <dt>Minimum time between calls</dt>
              <dd>{auto ? `${auto.call_interval_seconds} seconds` : "—"}</dd>
            </div>
            <div>
              <dt>Calendar reminder</dt>
              <dd>
                {auto
                  ? `${auto.calendar_reminder_minutes} minutes before`
                  : "—"}
              </dd>
            </div>
            <div>
              <dt>Task reminder time</dt>
              <dd>
                {auto
                  ? `${String(auto.task_reminder_hour).padStart(2, "0")}:00`
                  : "—"}
              </dd>
            </div>
          </dl>
          <p className="form-note">
            Change these defaults in your backend configuration. Reminder times
            can be edited individually.
          </p>
          {auto?.monitor?.reason && (
            <ErrorBox error={new Error(auto.monitor.reason)} />
          )}
          {auto?.monitor?.source_errors &&
            Object.entries(auto.monitor.source_errors).map(
              ([source, message]) => (
                <ErrorBox
                  key={source}
                  error={new Error(`${source}: ${message}`)}
                />
              ),
            )}
        </section>
        <div>
          <section className="panel settings-panel">
            <PanelHeading title="The voice behind Orbit" />
            <div className="voice-setting">
              <span className="stat-icon purple">
                <Sparkles size={20} />
              </span>
              <div>
                <h3>Thoughtful. Quick. Conversational.</h3>
                <p>
                  Say “thanks” or “bye” when you’re done. Orbit will say goodbye
                  and end the call.
                </p>
              </div>
            </div>
            <dl className="settings-list">
              <div>
                <dt>Language model</dt>
                <dd className="model-name">{data?.voice.llm_model || "—"}</dd>
              </div>
              <div>
                <dt>Speech recognition</dt>
                <dd className="model-name">{data?.voice.stt_model || "—"}</dd>
              </div>
            </dl>
          </section>
          <section className="panel settings-panel session-panel">
            <ShieldCheck size={21} />
            <h3>Just your workspace</h3>
            <p>
              You’re signed in with a private browser session. Sign out on
              shared computers.
            </p>
            <Button variant="secondary" onClick={logout}>
              Sign out
            </Button>
          </section>
        </div>
      </div>
    </>
  );
}
