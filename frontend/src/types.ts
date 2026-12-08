export type ReminderStatus =
  | "scheduled"
  | "connecting"
  | "in_call"
  | "notified"
  | "completed"
  | "canceled"
  | "failed"
  | "uncertain"
  | "expired";
export interface Reminder {
  id: string;
  title: string;
  notes: string;
  remind_at: string;
  timezone: string;
  status: ReminderStatus;
  delivery_state: string;
  revision: number;
  source: string;
  source_reference: Record<string, string>;
  created_at: string;
  updated_at: string;
  batch_id: string | null;
  schedule_overridden: boolean;
  google_sync?: "pending" | "synced" | "failed" | null;
  existing_call_may_continue?: boolean;
}
export interface ReminderPage {
  reminders: Reminder[];
  total: number;
  next_offset: number | null;
}
export interface Call {
  session_id: string;
  status: string;
  title?: string;
  item_count?: number;
  room_name: string;
  created_at: number;
  updated_at: number;
  duration_seconds?: number;
  answered_at?: number;
  agent_ready_at?: number;
  greeting_started_at?: number;
  error?: string;
}
export interface CallPage {
  calls: Call[];
  total: number;
  next_offset: number | null;
}
export interface Automation {
  enabled: boolean;
  paused: boolean;
  google_authorized: boolean;
  heartbeat_recent: boolean;
  poll_seconds: number;
  call_interval_seconds: number;
  calendar_reminder_minutes: number;
  task_reminder_hour: number;
  timezone: string;
  notifications: Record<string, number>;
  monitor?: {
    state: string;
    heartbeat: number;
    reason?: string;
    google_reason?: string;
    source_errors?: Record<string, string>;
    dispatch?: string;
  };
}
export interface GoogleStatus {
  connected: boolean;
  token_present: boolean;
  email_address?: string;
  services?: Record<string, { connected: boolean; error?: string }>;
  setup_required?: string;
}
export interface Workspace {
  timezone: string;
  owner_phone: string;
  reminder_counts: Record<string, number>;
  calls_today: number;
  recent_calls: Call[];
  automation: Automation;
  google_connect_url: string;
  voice: { llm_model: string; stt_model: string };
}
export interface Email {
  id: string;
  thread_id?: string;
  from: string;
  to: string;
  subject: string;
  date: string;
  snippet: string;
  labels: string[];
  body?: string;
  body_truncated?: boolean;
}
export interface EmailPage {
  messages: Email[];
  next_page_token?: string;
}
export interface Task {
  id: string;
  title: string;
  notes?: string;
  status: string;
  due?: string;
  completed?: string;
}
export interface TaskList {
  id: string;
  title: string;
}
export interface CalendarEvent {
  id: string;
  summary?: string;
  description?: string;
  location?: string;
  status?: string;
  htmlLink?: string;
  start: { dateTime?: string; date?: string };
  end: { dateTime?: string; date?: string };
}
export type Page =
  | "home"
  | "voice"
  | "overview"
  | "reminders"
  | "inbox"
  | "calendar"
  | "tasks"
  | "calls"
  | "connections"
  | "settings";
