import { useEffect, useId, useRef, type ReactNode } from "react";
import {
  X,
  LoaderCircle,
  ArrowUpRight,
  Inbox,
  Bell,
  CalendarDays,
  CheckCheck,
  AlertCircle,
} from "lucide-react";
import type { Reminder } from "./types";
import { sourceName } from "./time";

export function OrbitMark({ className = "" }: { className?: string }) {
  return (
    <svg
      className={`orbit-mark ${className}`}
      viewBox="0 0 40 40"
      fill="none"
      aria-hidden="true"
    >
      <rect width="40" height="40" fill="currentColor" />
      <circle cx="20" cy="20" r="9" stroke="white" strokeWidth="2.2" />
      <ellipse
        cx="20"
        cy="20"
        rx="16"
        ry="6"
        stroke="white"
        strokeWidth="1.8"
        transform="rotate(-38 20 20)"
      />
      <circle cx="31" cy="10" r="3" fill="#3d8eff" />
    </svg>
  );
}
export function Spinner({ small = false }: { small?: boolean }) {
  return (
    <LoaderCircle
      className={`spin ${small ? "small" : ""}`}
      size={small ? 15 : 20}
      aria-label="Loading"
    />
  );
}
export function Button({
  children,
  variant = "primary",
  busy,
  className = "",
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  busy?: boolean;
}) {
  return (
    <button
      {...props}
      disabled={props.disabled || busy}
      className={`button ${variant} ${className}`}
      aria-busy={busy}
    >
      {busy && <Spinner small />}
      {children}
    </button>
  );
}
export function IconButton({
  label,
  children,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      {...props}
      className={`icon-button ${props.className || ""}`}
      aria-label={label}
      title={label}
    >
      {children}
    </button>
  );
}
export function Badge({
  status,
  children,
}: {
  status: string;
  children?: ReactNode;
}) {
  const label = status.replaceAll("_", " ");
  return (
    <span className={`badge status-${status}`}>
      <span className="status-dot" />
      {children || label.charAt(0).toUpperCase() + label.slice(1)}
    </span>
  );
}
export function SourceIcon({
  source,
  className = "",
}: {
  source: string;
  className?: string;
}) {
  const Icon =
    source === "new_email"
      ? Inbox
      : source === "calendar_due"
        ? CalendarDays
        : source === "manual_reminder"
          ? Bell
          : CheckCheck;
  return (
    <span
      className={`source-icon source-${source} ${className}`}
      title={sourceName(source)}
    >
      <Icon size={17} strokeWidth={1.7} />
    </span>
  );
}
export function ErrorBox({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  if (!error) return null;
  return (
    <div className="error-box" role="alert">
      <AlertCircle size={18} />
      <div>
        {error instanceof Error ? error.message : "Something went wrong."}
        {retry && (
          <button className="text-button" onClick={retry}>
            Try again
          </button>
        )}
      </div>
    </div>
  );
}
export function Empty({
  icon,
  title,
  text,
  action,
}: {
  icon?: ReactNode;
  title: string;
  text: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <div className="empty-icon">{icon || <Inbox size={24} />}</div>
      <h3>{title}</h3>
      <p>{text}</p>
      {action}
    </div>
  );
}
export function SectionHeader({
  eyebrow,
  title,
  text,
  action,
}: {
  eyebrow?: string;
  title: string;
  text?: string;
  action?: ReactNode;
}) {
  return (
    <div className="page-heading">
      <div>
        {eyebrow && <span className="eyebrow">{eyebrow}</span>}
        <h1>{title}</h1>
        {text && <p>{text}</p>}
      </div>
      {action}
    </div>
  );
}
export function Modal({
  title,
  subtitle,
  children,
  onClose,
  wide = false,
}: {
  title: string;
  subtitle?: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useId();
  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      element?.close();
      document.body.style.overflow = previous;
    };
  }, []);
  return (
    <dialog
      ref={dialog}
      className={`modal ${wide ? "wide" : ""}`}
      aria-labelledby={heading}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === dialog.current) onClose();
      }}
    >
      <div className="modal-inner">
        <header className="modal-heading">
          <div>
            <h2 id={heading}>{title}</h2>
            {subtitle && <p>{subtitle}</p>}
          </div>
          <IconButton label="Close dialog" onClick={onClose}>
            <X size={20} />
          </IconButton>
        </header>
        {children}
      </div>
    </dialog>
  );
}
export function ReminderLine({
  reminder,
  time,
  onClick,
  onComplete,
}: {
  reminder: Reminder;
  time: ReactNode;
  onClick: () => void;
  onComplete?: () => void;
}) {
  return (
    <div className="reminder-line">
      <button
        className={`check-circle ${reminder.status === "completed" ? "checked" : ""}`}
        aria-label={`Complete ${reminder.title}`}
        onClick={onComplete || onClick}
        disabled={reminder.status === "completed"}
      >
        {reminder.status === "completed" && <CheckCheck size={13} />}
      </button>
      <button className="row-main" onClick={onClick}>
        <span className="row-title">{reminder.title}</span>
        <span className="row-subtitle">
          <SourceIcon source={reminder.source} />
          {sourceName(reminder.source)}
          <span className="mid-dot">·</span>
          {time}
        </span>
      </button>
      <button
        className="row-open"
        onClick={onClick}
        aria-label={`Open ${reminder.title}`}
      >
        <ArrowUpRight size={17} />
      </button>
    </div>
  );
}
export function Skeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="skeleton-list" aria-label="Loading content" role="status">
      {Array.from({ length: rows }, (_, i) => (
        <div className="skeleton-row" key={i}>
          <span />
          <div>
            <span />
            <span />
          </div>
        </div>
      ))}
    </div>
  );
}
export function GoogleGlyph() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="#4285F4"
        d="M21.6 12.23c0-.71-.06-1.39-.18-2.05H12v3.88h5.38a4.6 4.6 0 0 1-2 3.02v2.5h3.24c1.89-1.74 2.98-4.3 2.98-7.35Z"
      />
      <path
        fill="#34A853"
        d="M12 22c2.7 0 4.96-.9 6.61-2.42l-3.24-2.5c-.9.6-2.04.97-3.37.97-2.6 0-4.81-1.76-5.6-4.13H3.05v2.58A10 10 0 0 0 12 22Z"
      />
      <path
        fill="#FBBC05"
        d="M6.4 13.92A6 6 0 0 1 6.08 12c0-.66.11-1.31.32-1.92V7.5H3.05A10 10 0 0 0 2 12c0 1.61.39 3.13 1.05 4.5l3.35-2.58Z"
      />
      <path
        fill="#EA4335"
        d="M12 5.95c1.47 0 2.79.5 3.82 1.49l2.86-2.87A9.6 9.6 0 0 0 12 2a10 10 0 0 0-8.95 5.5l3.35 2.58C7.19 7.71 9.4 5.95 12 5.95Z"
      />
    </svg>
  );
}
