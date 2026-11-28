import { lazy, Suspense, useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  Bell,
  CalendarDays,
  CheckCheck,
  House,
  Inbox as InboxIcon,
  LayoutDashboard,
  Link2,
  Phone,
  Search,
  Settings2,
  ShieldCheck,
  X,
} from "lucide-react";
import { api, ApiError, post, qs } from "./api";
import {
  Button,
  ErrorBox,
  IconButton,
  Modal,
  OrbitMark,
  Skeleton,
  Spinner,
} from "./components";
import {
  CallDetail,
  CallForm,
  ComposeForm,
  EmailReader,
  EventForm,
  ReminderForm,
  TaskForm,
} from "./forms";
import { Calendar, Inbox, Tasks } from "./google-pages";
import {
  navigate,
  useDebounce,
  useGoogle,
  usePage,
  useWorkspace,
} from "./hooks";
import {
  AutomationControl,
  Calls,
  Connections,
  Overview,
  Reminders,
  Settings,
} from "./pages";
import { displayDate, initials, nowIn } from "./time";
import type { Page, ReminderPage } from "./types";
import { UIContext, type ModalState } from "./ui";
import VoiceSphere from "./VoiceSphere";

const BrowserVoice = lazy(() => import("./BrowserVoice"));

interface Session {
  authenticated: boolean;
  expires_at?: number;
}
const navigation = [
  { id: "home", label: "Home", icon: House },
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "reminders", label: "Reminders", icon: Bell },
  { id: "inbox", label: "Inbox", icon: InboxIcon },
  { id: "calendar", label: "Calendar", icon: CalendarDays },
  { id: "tasks", label: "Google Tasks", icon: CheckCheck },
  { id: "calls", label: "Calls", icon: Phone },
] as const;
const secondary = [
  { id: "connections", label: "Connections", icon: Link2 },
  { id: "settings", label: "Settings", icon: Settings2 },
] as const;

export default function App() {
  const page = usePage();
  const client = useQueryClient();
  const session = useQuery({
    queryKey: ["session"],
    queryFn: () => api<Session>("/session"),
    retry: false,
    refetchInterval: 60000,
  });
  useEffect(
    () =>
      client.getQueryCache().subscribe((event) => {
        if (
          event.type === "updated" &&
          event.query.queryKey[0] !== "session" &&
          event.query.state.error instanceof ApiError &&
          event.query.state.error.status === 401
        )
          client.setQueryData(["session"], { authenticated: false });
      }),
    [client],
  );
  if (session.isPending)
    return (
      <div className="boot-screen">
        <OrbitMark />
        <Spinner />
        <span>Getting your orbit ready…</span>
      </div>
    );
  if (session.error)
    return (
      <div className="boot-screen">
        <OrbitMark />
        <ErrorBox error={session.error} retry={() => session.refetch()} />
      </div>
    );
  return session.data?.authenticated ? (
    <WorkspaceApp page={page} />
  ) : (
    <Login
      onSuccess={(data) => {
        client.removeQueries({
          predicate: (query) => query.queryKey[0] !== "session",
        });
        client.setQueryData(["session"], data);
      }}
    />
  );
}
function Login({ onSuccess }: { onSuccess: (data: Session) => void }) {
  const [token, setToken] = useState("");
  const mutation = useMutation({
    mutationFn: () => post<Session>("/session", { token: token.trim() }),
    onSuccess: (data) => {
      setToken("");
      onSuccess(data);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    mutation.mutate();
  };
  return (
    <main className="voice-login">
      <section className="voice-login-center">
        <VoiceSphere reactive floating />
        <h1>Orbit</h1>
        <form onSubmit={submit}>
          <label className="field">
            <span>Workspace access token</span>
            <input
              type="password"
              required
              autoComplete="off"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              placeholder="Enter your access token"
            />
          </label>
          <ErrorBox error={mutation.error} />
          <Button type="submit" busy={mutation.isPending}>
            Enter your workspace
            <ArrowRight size={16} />
          </Button>
          <p className="token-help">
            Use <code>ORBIT_API_TOKEN</code> from <code>backend/.env</code>.
          </p>
        </form>
      </section>
    </main>
  );
}

function WorkspaceApp({ page }: { page: Page }) {
  const client = useQueryClient();
  const workspace = useWorkspace(page !== "voice" && page !== "home");
  const google = useGoogle(page !== "voice" && page !== "home");
  const [modal, setModal] = useState<ModalState>(null);
  const [search, setSearch] = useState(false);
  const [toast, setToast] = useState("");
  useEffect(() => {
    document.title = `${page === "home" ? "Home" : [...navigation, ...secondary].find((item) => item.id === page)?.label || "Talk to Orbit"} · Orbit`;
  }, [page]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        setSearch(true);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(""), 6000);
    return () => clearTimeout(timer);
  }, [toast]);
  const logout = async () => {
    try {
      await api("/session", { method: "DELETE" });
      client.setQueryData(["session"], { authenticated: false });
      client.removeQueries({
        predicate: (query) => query.queryKey[0] !== "session",
      });
    } catch (error) {
      setToast(
        error instanceof Error
          ? error.message
          : "Could not sign out. Try again.",
      );
    }
  };
  const email = google.data?.email_address;
  const label =
    [...navigation, ...secondary].find((item) => item.id === page)?.label ||
    "Overview";
  if (page === "home" || page === "voice")
    return (
      <Suspense
        fallback={
          <div className="boot-screen">
            <Spinner />
          </div>
        }
      >
        <BrowserVoice presentation="page" close={() => navigate("overview")} />
      </Suspense>
    );
  return (
    <UIContext.Provider value={{ open: setModal, notify: setToast }}>
      <div className="app-shell">
        <header className="workspace-header">
          <div className="masthead">
            <a href="#/home" className="brand" aria-label="Orbit home">
              <OrbitMark />
              <span>
                orbit<span className="brand-period">.</span>
              </span>
              <small>Personal assistant</small>
            </a>
            <div className="masthead-tools">
              <button
                className="global-search"
                onClick={() => setSearch(true)}
                aria-label="Search workspace"
              >
                <Search size={16} />
                <span>Find a reminder</span>
                <kbd>⌘ K</kbd>
              </button>
              <button
                className="avatar small-avatar"
                aria-label="Open your settings"
                onClick={() => navigate("settings")}
              >
                {email ? initials(email) : "YO"}
              </button>
            </div>
          </div>
          <div className="navigation-strip">
            <nav aria-label="Main navigation">
              {navigation.map((item, index) => (
                <a
                  key={item.id}
                  href={`#/${item.id}`}
                  className={page === item.id ? "active" : ""}
                  aria-current={page === item.id ? "page" : undefined}
                >
                  <span className="nav-index" aria-hidden="true">
                    0{index + 1}
                  </span>
                  <item.icon size={16} strokeWidth={1.6} />
                  <span>{item.label}</span>
                  {item.id === "reminders" &&
                    !!workspace.data?.reminder_counts.scheduled && (
                      <span className="nav-count" aria-hidden="true">
                        {workspace.data.reminder_counts.scheduled}
                      </span>
                    )}
                </a>
              ))}
            </nav>
            <nav
              className="secondary-navigation"
              aria-label="Workspace settings"
            >
              {secondary.map((item) => (
                <a
                  key={item.id}
                  href={`#/${item.id}`}
                  className={page === item.id ? "active" : ""}
                  aria-current={page === item.id ? "page" : undefined}
                >
                  <item.icon size={16} strokeWidth={1.6} />
                  <span>{item.label}</span>
                </a>
              ))}
            </nav>
          </div>
        </header>
        <div className="main-shell">
          <div className="topbar">
            <div className="breadcrumb">
              <span>PERSONAL WORKSPACE</span>
              <span className="breadcrumb-slash">/</span>
              <strong>{label}</strong>
            </div>
            <AutomationControl compact />
          </div>
          <main id="main-content" className={`content page-${page}`}>
            {page === "overview" ? (
              <Overview />
            ) : page === "reminders" ? (
              <Reminders />
            ) : page === "inbox" ? (
              <Inbox />
            ) : page === "calendar" ? (
              <Calendar />
            ) : page === "tasks" ? (
              <Tasks />
            ) : page === "calls" ? (
              <Calls />
            ) : page === "connections" ? (
              <Connections />
            ) : (
              <Settings logout={logout} />
            )}
          </main>
          <footer className="workspace-footer">
            <span>
              <span className="footer-square" />
              Orbit / Personal assistant
            </span>
            <span>
              {workspace.data?.timezone || "Your personal workspace"} ·{" "}
              {nowIn(workspace.data?.timezone).toFormat("ccc, d LLL")}
            </span>
          </footer>
        </div>
      </div>
      {modal?.kind === "reminder" && (
        <ReminderForm item={modal.item} close={() => setModal(null)} />
      )}
      {modal?.kind === "voice" && (
        <Suspense
          fallback={
            <div className="voice-loading" role="status">
              <Spinner />
              Opening voice conversation…
            </div>
          }
        >
          <BrowserVoice close={() => setModal(null)} />
        </Suspense>
      )}
      {modal?.kind === "call" && <CallForm close={() => setModal(null)} />}
      {modal?.kind === "call-detail" && (
        <CallDetail item={modal.item} close={() => setModal(null)} />
      )}
      {modal?.kind === "email" && (
        <EmailReader item={modal.item} close={() => setModal(null)} />
      )}
      {modal?.kind === "compose" && (
        <ComposeForm close={() => setModal(null)} />
      )}
      {modal?.kind === "task" && (
        <TaskForm
          item={modal.item}
          listId={modal.listId}
          close={() => setModal(null)}
        />
      )}
      {modal?.kind === "event" && (
        <EventForm
          item={modal.item}
          date={modal.date}
          close={() => setModal(null)}
        />
      )}
      {search && (
        <SearchDialog
          close={() => setSearch(false)}
          open={(item) => {
            setSearch(false);
            setModal({ kind: "reminder", item });
          }}
        />
      )}
      {toast && (
        <div className="toast" role="status">
          <ShieldCheck size={18} />
          <span>{toast}</span>
          <IconButton label="Dismiss notification" onClick={() => setToast("")}>
            <X size={16} />
          </IconButton>
        </div>
      )}
    </UIContext.Provider>
  );
}
function SearchDialog({
  close,
  open,
}: {
  close: () => void;
  open: (item: import("./types").Reminder) => void;
}) {
  const [search, setSearch] = useState("");
  const term = useDebounce(search);
  const zone = useWorkspace().data?.timezone;
  const query = useQuery({
    queryKey: ["search", term],
    queryFn: () =>
      api<ReminderPage>(`/reminders${qs({ query: term, limit: 10 })}`),
  });
  return (
    <Modal
      title="Find something in your orbit"
      subtitle="Search reminders by title or notes."
      onClose={close}
    >
      <label className="search-field modal-search">
        <Search size={18} />
        <input
          autoFocus
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="What are you looking for?"
          aria-label="Search all reminders"
        />
      </label>
      {query.isPending ? (
        <Skeleton rows={3} />
      ) : query.error ? (
        <ErrorBox error={query.error} />
      ) : query.data?.reminders.length ? (
        <div className="search-results">
          {query.data.reminders.map((item) => (
            <button key={item.id} onClick={() => open(item)}>
              <Bell size={17} />
              <span>
                <strong>{item.title}</strong>
                <small>{displayDate(item.remind_at, zone)}</small>
              </span>
              <ArrowRight size={16} />
            </button>
          ))}
        </div>
      ) : (
        <p className="search-no-results">
          No reminders found. Try a different word.
        </p>
      )}
      <div className="search-shortcuts">
        Jump to
        {navigation
          .filter((item) => item.id !== "overview")
          .map((item) => (
            <button
              key={item.id}
              onClick={() => {
                close();
                navigate(item.id);
              }}
            >
              <item.icon size={14} />
              {item.label}
            </button>
          ))}
      </div>
    </Modal>
  );
}
