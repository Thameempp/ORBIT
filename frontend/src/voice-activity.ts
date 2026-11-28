import {
  readConnectionReports,
  type ConnectionReport,
} from "./connection-repair";

export const ACTIVITY_TOPIC = "orbit.activity";
const actions = {
  connection: ["repair"],
  github: ["list", "read", "search"],
  task: ["create", "update", "complete", "list", "search", "read", "move"],
  task_list: ["create"],
  event: ["create", "update", "list"],
  reminder: [
    "create",
    "update",
    "snooze",
    "complete",
    "cancel",
    "list",
    "read",
  ],
  email: ["send", "draft", "list", "read"],
};
export interface VoiceResultItem {
  title: string;
  match_type?: "exact" | "keyword" | "partial" | "similar" | "related";
  subtitle?: string;
  preview?: string;
  when?: string;
  ends_at?: string;
  date_only?: boolean;
  completed?: boolean;
  unread?: boolean;
}
export interface VoiceActivityResult {
  connections?: ConnectionReport[];
  search_complete?: boolean;
  items?: VoiceResultItem[];
  count?: number;
  has_more?: boolean;
  timezone?: string;
  body?: string;
  body_truncated?: boolean;
  recipient?: string;
  scope?: string;
  query?: string;
  created?: boolean;
  already_in_list?: boolean;
}
export interface VoiceActivity {
  id: string;
  kind: keyof typeof actions;
  action: string;
  title: string;
  status: "running" | "succeeded" | "failed" | "uncertain";
  result?: VoiceActivityResult;
  started_at?: number;
  finished_at?: number;
}

function record(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}
function boundedText(value: unknown, max: number): value is string | undefined {
  return (
    value === undefined || (typeof value === "string" && value.length <= max)
  );
}
function resultData(value: unknown): VoiceActivityResult | undefined {
  if (
    !record(value) ||
    !boundedText(value.timezone, 80) ||
    !boundedText(value.recipient, 508) ||
    !boundedText(value.scope, 200) ||
    !boundedText(value.query, 400) ||
    !boundedText(value.body, 2400) ||
    (value.has_more !== undefined && typeof value.has_more !== "boolean") ||
    (value.search_complete !== undefined &&
      typeof value.search_complete !== "boolean") ||
    (value.body_truncated !== undefined &&
      typeof value.body_truncated !== "boolean") ||
    (value.created !== undefined && typeof value.created !== "boolean") ||
    (value.already_in_list !== undefined &&
      typeof value.already_in_list !== "boolean")
  )
    return;
  const result: VoiceActivityResult = {
    search_complete: value.search_complete as boolean | undefined,
    timezone: value.timezone,
    recipient: value.recipient,
    scope: value.scope,
    query: value.query,
    created: value.created as boolean | undefined,
    already_in_list: value.already_in_list as boolean | undefined,
    body: value.body,
    has_more: value.has_more as boolean | undefined,
    body_truncated: value.body_truncated as boolean | undefined,
  };
  if (value.connections !== undefined) {
    const connections = readConnectionReports(value.connections);
    if (!connections) return;
    result.connections = connections;
  }
  if (value.items !== undefined) {
    if (
      !Array.isArray(value.items) ||
      value.items.length > 12 ||
      typeof value.count !== "number" ||
      !Number.isInteger(value.count) ||
      value.count < value.items.length ||
      value.count > 100000
    )
      return;
    const items: VoiceResultItem[] = [];
    for (const item of value.items) {
      if (
        !record(item) ||
        typeof item.title !== "string" ||
        item.title.length > 240 ||
        (item.match_type !== undefined &&
          (typeof item.match_type !== "string" ||
            !["exact", "keyword", "partial", "similar", "related"].includes(
              item.match_type,
            ))) ||
        !boundedText(item.subtitle, 280) ||
        !boundedText(item.preview, 320) ||
        !boundedText(item.when, 128) ||
        !boundedText(item.ends_at, 128) ||
        ["date_only", "completed", "unread"].some(
          (key) => item[key] !== undefined && typeof item[key] !== "boolean",
        )
      )
        return;
      items.push({
        title: item.title,
        match_type: item.match_type as VoiceResultItem["match_type"],
        subtitle: item.subtitle,
        preview: item.preview,
        when: item.when,
        ends_at: item.ends_at,
        date_only: item.date_only as boolean | undefined,
        completed: item.completed as boolean | undefined,
        unread: item.unread as boolean | undefined,
      });
    }
    result.items = items;
    result.count = value.count;
  }
  return result;
}

export function readVoiceActivity(
  payload: Uint8Array,
): VoiceActivity | undefined {
  if (payload.byteLength > 12288) return;
  try {
    const value = JSON.parse(new TextDecoder().decode(payload));
    if (
      !value ||
      typeof value !== "object" ||
      typeof value.id !== "string" ||
      !/^[a-f0-9]{32}$/i.test(value.id) ||
      !Object.hasOwn(actions, value.kind) ||
      !actions[value.kind as keyof typeof actions].includes(value.action) ||
      typeof value.title !== "string" ||
      value.title.length > 360 ||
      !["running", "succeeded", "failed", "uncertain"].includes(value.status)
    )
      return;
    const result =
      value.result === undefined ? undefined : resultData(value.result);
    if (value.result !== undefined && !result) return;
    return {
      id: value.id,
      kind: value.kind,
      action: value.action,
      title: value.title,
      status: value.status,
      result,
      started_at:
        typeof value.started_at === "number" &&
        Number.isFinite(value.started_at) &&
        value.started_at > 0
          ? value.started_at
          : undefined,
      finished_at:
        typeof value.finished_at === "number" &&
        Number.isFinite(value.finished_at) &&
        value.finished_at > 0
          ? value.finished_at
          : undefined,
    };
  } catch {
    return;
  }
}

export function applyVoiceActivity(
  previous: VoiceActivity[],
  event: VoiceActivity,
  now = Date.now(),
): VoiceActivity[] {
  const index = previous.findIndex((item) => item.id === event.id);
  if (index < 0)
    return [
      ...previous,
      {
        ...event,
        started_at: event.started_at ?? now,
        finished_at:
          event.status === "running" ? undefined : (event.finished_at ?? now),
      },
    ];
  const existing = previous[index];
  if (
    (existing.status !== "running" && existing.status !== "uncertain") ||
    existing.kind !== event.kind ||
    existing.action !== event.action
  )
    return previous;
  if (existing.status === "uncertain" && event.status === "running")
    return previous;
  if (existing.status === event.status && existing.title === event.title)
    return previous;
  return previous.map((item, at) =>
    at === index
      ? {
          ...event,
          started_at: event.started_at ?? existing.started_at,
          finished_at:
            event.status === "running" ? undefined : (event.finished_at ?? now),
        }
      : item,
  );
}
