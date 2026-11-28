import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, MessageSquare } from "lucide-react";
import { DateTime } from "luxon";
import { api } from "./api";
import { Button, ErrorBox, Modal, Spinner } from "./components";
import { DEFAULT_ZONE } from "./time";

interface SavedSession {
  id: string;
  title: string;
  created_at: number;
  updated_at: number;
  message_count: number;
}
interface SessionPage {
  conversations: SavedSession[];
  next_offset: number | null;
  total: number;
  retention?: { min_seconds: number; min_user_messages: number };
}

export default function VoiceSessions({
  currentId,
  selectingId,
  onSelect,
  onClose,
}: {
  currentId?: string;
  selectingId?: string;
  onSelect: (id: string) => Promise<void>;
  onClose: () => void;
}) {
  const [sessions, setSessions] = useState<SavedSession[]>([]);
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const [retention, setRetention] = useState({
    min_seconds: 60,
    min_user_messages: 4,
  });
  const [nextOffset, setNextOffset] = useState<number | null>(0);
  const [error, setError] = useState<unknown>(null);
  const [failedSelection, setFailedSelection] = useState<string>();
  const request = useRef<AbortController | null>(null);

  async function load(offset: number) {
    request.current?.abort();
    const abort = new AbortController();
    request.current = abort;
    setLoading(true);
    setError(null);
    setFailedSelection(undefined);
    try {
      const page = await api<SessionPage>(
        `/voice/conversations?limit=20&offset=${offset}`,
        { signal: abort.signal },
      );
      if (abort.signal.aborted) return;
      setSessions((previous) => {
        const combined =
          offset === 0
            ? page.conversations
            : [...previous, ...page.conversations];
        return combined.filter(
          (item, index) =>
            combined.findIndex((other) => other.id === item.id) === index,
        );
      });
      setNextOffset(page.next_offset);
      if (page.retention) setRetention(page.retention);
      setLoaded(true);
    } catch (error) {
      if (!abort.signal.aborted) setError(error);
    } finally {
      if (!abort.signal.aborted) setLoading(false);
    }
  }
  useEffect(() => {
    void load(0);
    return () => request.current?.abort();
  }, []);

  async function select(id: string) {
    setError(null);
    setFailedSelection(undefined);
    try {
      await onSelect(id);
    } catch (error) {
      setError(error);
      setFailedSelection(id);
    }
  }

  return (
    <Modal
      title="Sessions"
      subtitle="Pick up an earlier conversation. Switching ends your current voice connection."
      onClose={() => {
        if (!selectingId) onClose();
      }}
    >
      <section
        className="voice-sessions"
        aria-label="Saved voice sessions"
        aria-busy={loading || !!selectingId}
      >
        <ErrorBox
          error={error}
          retry={
            !selectingId && !loading
              ? () => {
                  if (failedSelection) void select(failedSelection);
                  else void load(nextOffset ?? 0);
                }
              : undefined
          }
        />
        {loading && !loaded && (
          <div className="voice-sessions-empty" role="status">
            <Spinner small /> Loading sessions…
          </div>
        )}
        {loaded && sessions.length === 0 && (
          <div className="voice-sessions-empty">
            <MessageSquare size={22} />
            <p>
              Longer conversations will appear here. Short sessions aren’t
              saved.
            </p>
          </div>
        )}
        <ul className="voice-session-list" aria-label="Saved conversations">
          {sessions.map((item) => {
            const current = item.id === currentId;
            const date = DateTime.fromSeconds(item.updated_at).setZone(
              DEFAULT_ZONE,
            );
            return (
              <li key={item.id}>
                <button
                  type="button"
                  className={`voice-session-row ${current ? "is-current" : ""}`}
                  aria-label={`Resume ${item.title}`}
                  aria-current={current ? "true" : undefined}
                  disabled={!!selectingId || current}
                  onClick={() => void select(item.id)}
                >
                  <span className="voice-session-copy">
                    <span className="voice-session-title">{item.title}</span>
                    <span className="voice-session-meta">
                      {date.isValid && (
                        <time dateTime={date.toISO()!}>
                          {date.toFormat("d LLL yyyy · h:mm a")}
                        </time>
                      )}
                      <span>
                        {item.message_count}{" "}
                        {item.message_count === 1 ? "message" : "messages"}
                      </span>
                    </span>
                  </span>
                  {current ? (
                    <span className="voice-session-current">Current</span>
                  ) : selectingId === item.id ? (
                    <Spinner small />
                  ) : (
                    <ArrowUpRight size={17} aria-hidden="true" />
                  )}
                </button>
              </li>
            );
          })}
        </ul>
        {loaded && nextOffset !== null && (
          <Button
            variant="secondary"
            className="voice-sessions-more"
            busy={loading}
            disabled={!!selectingId}
            onClick={() => void load(nextOffset)}
          >
            Load older sessions
          </Button>
        )}
        <p className="voice-sessions-note">
          Saved after {retention.min_seconds} seconds of conversation or{" "}
          {retention.min_user_messages} user messages. After choosing a session,
          tap the globe when you’re ready to talk.
        </p>
      </section>
    </Modal>
  );
}
