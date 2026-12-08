import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "./App";
import { createCallIntent } from "./api";
import { inputTime, relativeTime, toOffsetISO } from "./time";

const reminder = {
  id: "r-1",
  title: "Review the proposal",
  notes: "Bring the draft",
  remind_at: "2030-11-04T14:15:32+05:30",
  timezone: "Asia/Kolkata",
  status: "scheduled",
  delivery_state: "pending",
  revision: 4,
  source: "manual_reminder",
  source_reference: {},
  created_at: "2026-11-03T10:00:00Z",
  updated_at: "2026-11-03T10:00:00Z",
  batch_id: null,
  schedule_overridden: false,
};
const workspace = {
  timezone: "Asia/Kolkata",
  owner_phone: "+12025550123",
  reminder_counts: { scheduled: 1, completed: 3 },
  calls_today: 2,
  recent_calls: [],
  google_connect_url: "/connect",
  automation: {
    enabled: true,
    paused: false,
    google_authorized: true,
    heartbeat_recent: true,
    poll_seconds: 10,
    call_interval_seconds: 30,
    calendar_reminder_minutes: 15,
    task_reminder_hour: 9,
    timezone: "Asia/Kolkata",
    notifications: {},
    monitor: { state: "monitoring" },
  },
  voice: { llm_model: "google/gemini", stt_model: "deepgram/flux" },
};
let authenticated = false;
let requests: { path: string; options: RequestInit }[];
let handler:
  ((path: string, options: RequestInit) => Response | undefined) | undefined;
const response = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
let client: QueryClient;
beforeEach(() => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  authenticated = false;
  requests = [];
  handler = undefined;
  window.location.hash = "";
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value() {
      this.setAttribute("open", "");
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value() {
      this.removeAttribute("open");
    },
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, options: RequestInit = {}) => {
      const path = String(input).replace("/api/v1", "");
      requests.push({ path, options });
      const custom = handler?.(path, options);
      if (custom) return custom;
      if (path === "/session") {
        if (options.method === "POST") authenticated = true;
        if (options.method === "DELETE") authenticated = false;
        return response({ authenticated });
      }
      if (path === "/workspace") return response(workspace);
      if (path === "/voice/conversations/current")
        return response({ conversation: null, messages: [], activities: [] });
      if (path === "/google/status")
        return response({
          connected: true,
          token_present: true,
          email_address: "owner@example.com",
          services: {
            gmail: { connected: true },
            tasks: { connected: true },
            calendar: { connected: true },
          },
        });
      if (path.startsWith("/reminders?"))
        return response({ reminders: [reminder], total: 1, next_offset: null });
      if (path === "/reminders/r-1" && options.method === "PATCH")
        return response({
          ...reminder,
          ...JSON.parse(String(options.body)),
          revision: 5,
        });
      if (path.startsWith("/outbound-calls?"))
        return response({ calls: [], total: 0, next_offset: null });
      return response({ detail: `Unexpected test request: ${path}` }, 500);
    }),
  );
  client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
});
afterEach(() => {
  vi.restoreAllMocks();
  cleanup();
  client.clear();
  vi.unstubAllGlobals();
});
function start() {
  return render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  );
}
async function enter() {
  window.location.hash = "#/overview";
  authenticated = true;
  start();
  await screen.findByRole("heading", { name: "Today, in focus." });
}

describe("workspace flows", () => {
  it("shows voice percentiles and sample counts from the session metrics API", async () => {
    handler = (path) =>
      path === "/voice/sessions/latency"
        ? response({
            turns: 8,
            window: 1000,
            stages: { first_audio_ms: { count: 6, p50: 825, p95: 1410 } },
          })
        : undefined;
    window.location.hash = "#/settings";
    authenticated = true;
    start();
    const panel = await screen.findByRole("region", { name: "Voice latency" });
    expect(
      await within(panel).findByText("p50 825 ms · p95 1410 ms · 6 samples"),
    ).toBeInTheDocument();
  });

  it("queues a Google update only when selected in the linked reminder editor", async () => {
    const linked = {
      ...reminder,
      source_reference: { task_id: "task-1", task_list_id: "list-1" },
    };
    handler = (path, options) => {
      if (path.startsWith("/reminders?"))
        return response({ reminders: [linked], total: 1, next_offset: null });
      if (path === "/reminders/r-1" && options.method === "PATCH")
        return response({ ...linked, google_sync: "pending" });
    };
    window.location.hash = "#/reminders";
    authenticated = true;
    start();
    const user = userEvent.setup();
    await user.click(await screen.findByText(linked.title));
    const sync = screen.getByRole("checkbox", {
      name: "Also update the linked Google task",
    });
    expect(sync).not.toBeChecked();
    await user.click(sync);
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("Saved in Orbit. Google sync is queued.");
    const request = requests.find(
      (item) =>
        item.path === "/reminders/r-1" && item.options.method === "PATCH",
    );
    expect(JSON.parse(String(request?.options.body))).toMatchObject({
      expected_revision: 4,
      sync_google: true,
    });
  });

  it("saves the overview automatic-call switch for every source and updates the other controls", async () => {
    let paused = false;
    handler = (path, options) => {
      if (path === "/workspace")
        return response({
          ...workspace,
          automation: { ...workspace.automation, paused },
        });
      if (path === "/automation/pause" && options.method === "POST") {
        paused = JSON.parse(String(options.body)).paused;
        return response({ paused });
      }
    };
    await enter();
    const user = userEvent.setup();
    const toggle = screen.getByRole("switch", {
      name: "Automatic outbound calls",
    });
    await waitFor(() => expect(toggle).toBeChecked());
    await user.click(toggle);
    await waitFor(() => expect(toggle).not.toBeChecked());
    await waitFor(() => expect(toggle).toBeEnabled());
    expect(
      screen.getByRole("button", { name: "Resume automatic calls" }),
    ).toBeInTheDocument();
    await act(async () => {
      await client.invalidateQueries({ queryKey: ["workspace"] });
    });
    expect(toggle).not.toBeChecked();
    await user.click(toggle);
    await waitFor(() => expect(toggle).toBeChecked());
    expect(
      requests
        .filter((r) => r.path === "/automation/pause")
        .map((r) => JSON.parse(String(r.options.body))),
    ).toEqual([{ paused: true }, { paused: false }]);
    expect(
      requests.find((r) => r.path === "/automation/pause")?.options.headers,
    ).toMatchObject({ "X-Orbit-Request": "web" });
  });
  it("keeps automatic calls on if saving the off switch fails", async () => {
    handler = (path) =>
      path === "/automation/pause"
        ? response({ detail: "Could not save automatic calls." }, 503)
        : undefined;
    await enter();
    const toggle = screen.getByRole("switch", {
      name: "Automatic outbound calls",
    });
    await waitFor(() => expect(toggle).toBeEnabled());
    await userEvent.setup().click(toggle);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Could not save automatic calls.",
    );
    expect(toggle).toBeChecked();
    await waitFor(() => expect(toggle).toBeEnabled());
  });
  it("signs in once without storing the API token in browser storage", async () => {
    start();
    const user = userEvent.setup();
    await user.type(
      await screen.findByLabelText("Workspace access token"),
      "private-test-token",
    );
    await user.click(
      screen.getByRole("button", { name: "Enter your workspace" }),
    );
    await screen.findByRole("heading", { name: "Talk to Orbit" });
    expect(
      screen.queryByRole("navigation", { name: "Main navigation" }),
    ).not.toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: /Workspace/ }));
    await screen.findByRole("heading", { name: "Today, in focus." });
    expect(
      requests.find(
        (request) =>
          request.path === "/session" && request.options.method === "POST",
      )?.options.body,
    ).toBe(JSON.stringify({ token: "private-test-token" }));
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(
      requests.find((request) => request.path === "/workspace")?.options
        .headers,
    ).not.toHaveProperty("Authorization");
    expect(
      screen.queryByDisplayValue("private-test-token"),
    ).not.toBeInTheDocument();
  });
  it("edits a reminder with its revision while preserving an unchanged schedule", async () => {
    await enter();
    const user = userEvent.setup();
    await user.click(await screen.findByText("Review the proposal"));
    const title = await screen.findByLabelText("Reminder");
    await user.clear(title);
    await user.type(title, "Review the final proposal");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByRole("status");
    await waitFor(() =>
      expect(
        requests.some(
          (r) => r.path === "/reminders/r-1" && r.options.method === "PATCH",
        ),
      ).toBe(true),
    );
    const request = requests.find(
      (r) => r.path === "/reminders/r-1" && r.options.method === "PATCH",
    )!;
    expect(JSON.parse(String(request.options.body))).toEqual({
      title: "Review the final proposal",
      notes: "Bring the draft",
      expected_revision: 4,
    });
    expect(request.options.headers).toMatchObject({ "X-Orbit-Request": "web" });
  });
  it("keeps a conflicted edit visible and offers to reload the current revision", async () => {
    handler = (path, options) =>
      path === "/reminders/r-1" && options.method === "PATCH"
        ? response(
            {
              detail:
                "Reminder changed. Fetch its latest revision before updating it.",
            },
            409,
          )
        : undefined;
    await enter();
    const user = userEvent.setup();
    await user.click(await screen.findByText("Review the proposal"));
    await user.click(
      await screen.findByRole("button", { name: "Save changes" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Reminder changed",
    );
    expect(
      screen.getByRole("button", { name: "Reload latest version" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
  it("only places a call on explicit submission, with an automatic idempotency key", async () => {
    const call = {
      session_id: "call-1",
      status: "connecting",
      room_name: "room-1",
      created_at: Date.now() / 1000,
      updated_at: Date.now() / 1000,
    };
    handler = (path, options) =>
      path === "/outbound-calls" && options.method === "POST"
        ? response(call, 202)
        : path === "/outbound-calls/call-1"
          ? response(call)
          : undefined;
    await enter();
    const user = userEvent.setup();
    await user.click(screen.getByRole("link", { name: "Calls" }));
    await user.click(
      (await screen.findAllByRole("button", { name: "Call me" }))[0],
    );
    expect(await screen.findByLabelText("Phone number")).toHaveValue(
      "+12025550123",
    );
    expect(
      requests.some(
        (r) => r.path === "/outbound-calls" && r.options.method === "POST",
      ),
    ).toBe(false);
    await user.click(screen.getByRole("button", { name: "Start call" }));
    expect(await screen.findByText("Connecting to Orbit…")).toBeInTheDocument();
    const request = requests.find(
      (r) => r.path === "/outbound-calls" && r.options.method === "POST",
    )!;
    expect(request.options.headers).toHaveProperty("Idempotency-Key");
    expect(JSON.parse(String(request.options.body)).phone_number).toBe(
      "+12025550123",
    );
    expect(screen.queryByText("You’re connected")).not.toBeInTheDocument();
  });
  it("opens browser voice from overview without dialing a phone or requesting a microphone yet", async () => {
    await enter();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Talk to Orbit" }));
    expect(
      await screen.findByRole("heading", { name: "Talk to Orbit" }),
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Start conversation",
      }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Phone number")).not.toBeInTheDocument();
    expect(
      requests.some(
        (request) =>
          request.path === "/outbound-calls" &&
          request.options.method === "POST",
      ),
    ).toBe(false);
    expect(requests.some((request) => request.path === "/voice/sessions")).toBe(
      false,
    );
  });
  it("writes Google task due dates as dates and timed events with the workspace offset", async () => {
    handler = (path, options) => {
      if (path === "/google/task-lists")
        return response({ task_lists: [{ id: "list-1", title: "My tasks" }] });
      if (path.startsWith("/google/tasks?") && !options.method)
        return response({ tasks: [] });
      if (path.startsWith("/google/tasks") && options.method === "POST")
        return response({ id: "task-1" }, 201);
      if (path.startsWith("/google/calendar/events?"))
        return response({ events: [] });
      if (path === "/google/calendar/events" && options.method === "POST")
        return response({ id: "event-1" }, 201);
      return undefined;
    };
    await enter();
    const user = userEvent.setup();
    await user.click(screen.getByRole("link", { name: "Google Tasks" }));
    await user.click(await screen.findByRole("button", { name: "New task" }));
    await user.type(screen.getByLabelText("Task"), "Prepare notes");
    await user.type(screen.getByLabelText("Due date · optional"), "2030-11-04");
    await user.click(screen.getByRole("button", { name: "Add task" }));
    await waitFor(() =>
      expect(
        requests.some(
          (r) =>
            r.path.startsWith("/google/tasks") && r.options.method === "POST",
        ),
      ).toBe(true),
    );
    expect(
      JSON.parse(
        String(
          requests.find(
            (r) =>
              r.path.startsWith("/google/tasks") && r.options.method === "POST",
          )!.options.body,
        ),
      ).due_date,
    ).toBe("2030-11-04");
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    await user.click(screen.getByRole("link", { name: "Calendar" }));
    await user.click(await screen.findByRole("button", { name: "New event" }));
    await user.type(screen.getByLabelText("Event"), "Planning");
    await user.clear(screen.getByLabelText("Starts"));
    await user.type(screen.getByLabelText("Starts"), "2030-11-04T09:30");
    await user.clear(screen.getByLabelText("Ends"));
    await user.type(screen.getByLabelText("Ends"), "2030-11-04T10:30");
    await user.click(screen.getByRole("button", { name: "Create event" }));
    await waitFor(() =>
      expect(
        requests.some(
          (r) =>
            r.path === "/google/calendar/events" && r.options.method === "POST",
        ),
      ).toBe(true),
    );
    const event = JSON.parse(
      String(
        requests.find(
          (r) =>
            r.path === "/google/calendar/events" && r.options.method === "POST",
        )!.options.body,
      ),
    );
    expect(event.start).toBe("2030-11-04T09:30:00+05:30");
    expect(event.end).toBe("2030-11-04T10:30:00+05:30");
  });
  it("shows sanitized email text and saves a draft without sending it", async () => {
    handler = (path, options) => {
      if (path.startsWith("/google/emails?"))
        return response({
          messages: [
            {
              id: "mail-1",
              from: "Sam <sam@example.com>",
              to: "owner@example.com",
              subject: "Project catch-up",
              date: "Tue, 03 Nov 2026 14:00:00 +0530",
              snippet: "Let’s catch up",
              labels: ["UNREAD"],
            },
          ],
        });
      if (path === "/google/emails/mail-1")
        return response({
          id: "mail-1",
          from: "Sam",
          subject: "Project catch-up",
          body: "<script>private text</script>",
          date: "",
          labels: [],
        });
      if (path === "/google/emails/drafts" && options.method === "POST")
        return response({ id: "draft-1" });
      return undefined;
    };
    await enter();
    const user = userEvent.setup();
    await user.click(screen.getByRole("link", { name: "Inbox" }));
    await user.click(
      await screen.findByRole("button", { name: /Project catch-up/ }),
    );
    expect(
      await screen.findByText("<script>private text</script>"),
    ).toBeInTheDocument();
    expect(document.querySelector(".email-body script")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Done" }));
    await user.click(screen.getByRole("button", { name: "Compose email" }));
    await user.type(screen.getByLabelText("To"), "sam@example.com");
    await user.type(screen.getByLabelText("Subject"), "A quick note");
    await user.type(screen.getByLabelText("Message"), "See you tomorrow.");
    await user.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() =>
      expect(requests.some((r) => r.path === "/google/emails/drafts")).toBe(
        true,
      ),
    );
    expect(requests.some((r) => r.path === "/google/emails/send")).toBe(false);
  });
  it("renders centered animation UI on home entering page and navigates to workspace", async () => {
    authenticated = true;
    window.location.hash = "#/home";
    start();
    expect(
      await screen.findByRole("button", {
        name: "Start conversation with Orbit",
      }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("navigation", { name: "Main navigation" }),
    ).not.toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("link", { name: /Workspace/ }));
    await screen.findByRole("heading", { name: "Today, in focus." });
    expect(screen.getByRole("link", { name: "Orbit home" })).toHaveAttribute(
      "href",
      "#/home",
    );
    await user.click(screen.getByRole("link", { name: "Home" }));
    expect(
      await screen.findByRole("button", {
        name: "Start conversation with Orbit",
      }),
    ).toBeInTheDocument();
  });
  it.each(["", "#/voice", "#/voice/", "#voice", "#/home/"])(
    "maps entry route %s to canonical home without loading the dashboard",
    async (hash) => {
      authenticated = true;
      window.location.hash = hash;
      start();
      expect(
        await screen.findByRole("button", {
          name: "Start conversation with Orbit",
        }),
      ).toBeInTheDocument();
      await waitFor(() => expect(window.location.hash).toBe("#/home"));
      expect(
        screen.queryByRole("navigation", { name: "Main navigation" }),
      ).not.toBeInTheDocument();
      expect(screen.queryByRole("log")).not.toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Start conversation" }),
      ).not.toBeInTheDocument();
      expect(document.querySelectorAll(".voice-center canvas")).toHaveLength(1);
      expect(
        requests.some((request) =>
          ["/workspace", "/google/status", "/voice/sessions"].includes(
            request.path,
          ),
        ),
      ).toBe(false);
    },
  );
});

describe("call intents and workspace time", () => {
  it("reuses call keys for retries, changing the key for a changed intent", () => {
    const intent = createCallIntent();
    const first = intent({ phone_number: "+12025550123" });
    expect(intent({ phone_number: "+12025550123" })).toBe(first);
    expect(intent({ phone_number: "+12025550124" })).not.toBe(first);
    expect(createCallIntent()({ phone_number: "+12025550123" })).not.toBe(
      first,
    );
  });
  it("sends an explicit workspace offset regardless of the browser time zone", () => {
    expect(toOffsetISO("2030-11-04T09:30", "Asia/Kolkata")).toBe(
      "2030-11-04T09:30:00+05:30",
    );
    expect(inputTime("2030-11-04T04:00:00Z", "Asia/Kolkata")).toBe(
      "2030-11-04T09:30",
    );
    expect(relativeTime("Tue, 03 Nov 2026 14:00:00 +0530")).not.toBe(
      "Date unavailable",
    );
  });
});
