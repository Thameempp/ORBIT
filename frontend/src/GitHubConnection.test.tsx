import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import GitHubConnection from "./GitHubConnection";
import VoiceActivities from "./VoiceActivities";
import { readVoiceActivity } from "./voice-activity";

let client: QueryClient;
let configured: boolean;
let connected: boolean;
let paths: string[];
let failed: boolean;
const response = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
beforeEach(() => {
  client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  configured = true;
  connected = true;
  paths = [];
  failed = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, options: RequestInit = {}) => {
      const url = new URL(input, "http://127.0.0.1:8001");
      const path = url.pathname;
      paths.push(path);
      if (path.endsWith("/status"))
        return response({
          configured,
          connected,
          login: connected ? "tester" : undefined,
          redirect_uri: "http://127.0.0.1:8001/api/v1/github/oauth/callback",
        });
      if (path.endsWith("/connection") && options.method === "DELETE") {
        connected = false;
        return new Response(null, { status: 204 });
      }
      if (path.endsWith("/oauth/start"))
        return response({ authorization_url: "https://evil.example/steal" });
      if (path.endsWith("/installations"))
        return response({ installations: [{ id: 22, account: "tester" }] });
      if (path.endsWith("/repositories"))
        return response({
          repositories: [
            {
              id: 7,
              full_name: "tester/project",
              private: true,
              language: "Python",
              description: "Orbit project",
              html_url: "https://github.com/tester/project",
            },
          ],
        });
      if (failed)
        return response(
          { detail: "GitHub access is restricted. Check App permissions." },
          503,
        );
      if (path.endsWith("/issues"))
        return response({
          issues: [
            {
              id: 12,
              number: 12,
              title:
                url.searchParams.get("page") === "2"
                  ? "Improve startup"
                  : "Fix microphone",
              state: "open",
            },
          ],
          next_page: url.searchParams.get("page") === "2" ? null : 2,
        });
      if (path.endsWith("/pulls"))
        return response({
          pull_requests: [
            { id: 13, number: 13, title: "Speed up replies", state: "open" },
          ],
        });
      if (path.endsWith("/issues/12"))
        return response({
          number: 12,
          title: "Fix microphone",
          body: "Plain text <script>unsafe()</script>",
          state: "open",
          html_url: "https://github.com/tester/project/issues/12",
        });
      if (path.endsWith("/pulls/13"))
        return response({
          number: 13,
          title: "Speed up replies",
          body: "Use streaming",
          state: "closed",
          merged: true,
          html_url: "https://github.com/tester/project/pull/13",
        });
      return response({ detail: "Unexpected request" }, 404);
    }),
  );
});
afterEach(() => {
  cleanup();
  client.clear();
  vi.unstubAllGlobals();
});
function show() {
  return render(
    <QueryClientProvider client={client}>
      <GitHubConnection />
    </QueryClientProvider>,
  );
}

describe("GitHub connection", () => {
  it("shows exact setup instructions without requesting private data before configuration", async () => {
    configured = false;
    connected = false;
    show();
    expect(await screen.findByText("Set up your GitHub App")).toBeVisible();
    expect(
      screen.getByText("http://127.0.0.1:8001/api/v1/github/oauth/callback"),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Connect GitHub" }),
    ).toBeDisabled();
    expect(paths).toEqual(["/api/v1/github/status"]);
  });
  it("browses actual repository issues, paginates and reads PRs as text", async () => {
    const user = userEvent.setup();
    show();
    expect(await screen.findByText("Connected as tester")).toBeVisible();
    await user.click(
      await screen.findByRole("button", { name: /tester\/project/ }),
    );
    await user.click(
      await screen.findByRole("button", { name: /Fix microphone/ }),
    );
    const detail = await screen.findByLabelText("Selected GitHub item");
    expect(
      await within(detail).findByText("Plain text <script>unsafe()</script>"),
    ).toBeVisible();
    expect(detail.querySelector("script")).toBeNull();
    await user.click(screen.getByRole("button", { name: "More issues" }));
    expect(
      await screen.findByRole("button", { name: /Improve startup/ }),
    ).toBeVisible();
    expect(screen.queryByLabelText("Selected GitHub item")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Pull requests" }));
    await user.click(
      await screen.findByRole("button", { name: /Speed up replies/ }),
    );
    expect(await screen.findByText("closed · Merged")).toBeVisible();
    expect(paths).toContain("/api/v1/github/repos/tester/project/pulls/13");
  });
  it("disconnects and clears private repository details from the UI and query cache", async () => {
    const user = userEvent.setup();
    show();
    await user.click(
      await screen.findByRole("button", { name: /tester\/project/ }),
    );
    expect(
      await screen.findByRole("button", { name: /Fix microphone/ }),
    ).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Disconnect GitHub" }));
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: /tester\/project/ }),
      ).toBeNull(),
    );
    expect(screen.queryByLabelText("GitHub repository details")).toBeNull();
    expect(
      client
        .getQueryCache()
        .findAll({ queryKey: ["github", "items"] })
        .every((query) => query.state.data === undefined),
    ).toBe(true);
    expect(
      await screen.findByRole("button", { name: "Connect GitHub" }),
    ).toBeEnabled();
  });
  it("shows access failures without falsely claiming no issues were found", async () => {
    const user = userEvent.setup();
    show();
    const repo = await screen.findByRole("button", { name: /tester\/project/ });
    failed = true;
    await user.click(repo);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "GitHub access is restricted",
    );
    expect(screen.queryByText(/No open issues/)).toBeNull();
  });
  it("does not navigate to an unexpected OAuth destination", async () => {
    connected = false;
    const user = userEvent.setup();
    show();
    await user.click(
      await screen.findByRole("button", { name: "Connect GitHub" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "invalid authorization address",
    );
  });
  it("accepts GitHub read activity and shows the same fetched titles beside the globe", () => {
    const packet = {
      id: "a".repeat(32),
      kind: "github",
      action: "list",
      title: "Issues · tester/project",
      status: "succeeded",
      result: {
        count: 1,
        items: [{ title: "Fix microphone", subtitle: "open" }],
        scope: "tester/project",
        has_more: true,
      },
    };
    const activity = readVoiceActivity(
      new TextEncoder().encode(JSON.stringify(packet)),
    );
    expect(activity).toBeDefined();
    render(<VoiceActivities items={[activity!]} />);
    expect(
      screen
        .getByLabelText("Orbit activity")
        .querySelector(".voice-activity-label"),
    ).toHaveTextContent("1 GitHub item found");
    expect(screen.getByText("Fix")).toBeVisible();
    expect(screen.getByText("More results available.")).toBeVisible();
    expect(
      readVoiceActivity(
        new TextEncoder().encode(
          JSON.stringify({ ...packet, action: "merge" }),
        ),
      ),
    ).toBeUndefined();
  });
});
