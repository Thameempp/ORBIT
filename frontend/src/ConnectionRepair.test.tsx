import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import ConnectionRepair, { ConnectionRepairResults } from "./ConnectionRepair";
import {
  authorizationAddress,
  type ConnectionReport,
} from "./connection-repair";
import { readVoiceActivity } from "./voice-activity";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const reconnect: ConnectionReport = {
  provider: "google",
  status: "needs_sign_in",
  message: "Approve access to reconnect Google.",
  action: "sign_in",
};
const packet = (connections: unknown) =>
  readVoiceActivity(
    new TextEncoder().encode(
      JSON.stringify({
        id: "a".repeat(32),
        kind: "connection",
        action: "repair",
        title: "Repair",
        status: "succeeded",
        result: { connections },
      }),
    ),
  );

describe("connection recovery", () => {
  it("repairs the selected provider without replaying the failed action or starting OAuth automatically", async () => {
    const fetch = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            success: false,
            connections: [reconnect],
            note: "Sign-in needs the owner.",
          }),
          { status: 200 },
        ),
    );
    vi.stubGlobal("fetch", fetch);
    const client = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={client}>
        <ConnectionRepair />
      </QueryClientProvider>,
    );
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText("Connection"), "google");
    await user.click(screen.getByRole("button", { name: "Fix connection" }));
    expect(
      await screen.findByRole("button", { name: "Reconnect Google" }),
    ).toBeVisible();
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch.mock.calls[0]).toEqual([
      "/api/v1/connections/repair",
      expect.objectContaining({
        method: "POST",
        credentials: "same-origin",
        body: JSON.stringify({ provider: "google" }),
        headers: expect.objectContaining({ "X-Orbit-Request": "web" }),
      }),
    ]);
    client.clear();
  });

  it("starts browser-bound OAuth only when the user clicks reconnect and shows sign-in errors", async () => {
    const fetch = vi.fn(
      async () =>
        new Response(
          JSON.stringify({ detail: "Google app setup needs attention." }),
          { status: 503 },
        ),
    );
    vi.stubGlobal("fetch", fetch);
    render(<ConnectionRepairResults connections={[reconnect]} />);
    expect(fetch).not.toHaveBeenCalled();
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Reconnect Google" }));
    await waitFor(() =>
      expect(
        screen.getByText("Google app setup needs attention."),
      ).toBeVisible(),
    );
    expect(fetch).toHaveBeenCalledWith(
      "/api/v1/google/oauth/start",
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("accepts sanitized repair packets and rejects injected or oversized actions", () => {
    expect(
      packet([{ ...reconnect, secret: "stripped" }])?.result?.connections,
    ).toEqual([reconnect]);
    expect(packet([{ ...reconnect, provider: "shell" }])).toBeUndefined();
    expect(
      packet([{ ...reconnect, action: "https://evil.example" }]),
    ).toBeUndefined();
    expect(packet([{ ...reconnect, provider: "voice" }])).toBeUndefined();
    expect(
      packet([{ ...reconnect, message: "x".repeat(1001) }]),
    ).toBeUndefined();
    expect(packet([reconnect, reconnect])).toBeUndefined();
  });

  it("allows only the expected OAuth provider and prevents credential-bearing redirects", () => {
    expect(
      authorizationAddress(
        "google",
        "https://accounts.google.com/o/oauth2/v2/auth?state=test",
      ),
    ).toContain("accounts.google.com");
    expect(
      authorizationAddress(
        "github",
        "https://github.com/login/oauth/authorize?state=test",
      ),
    ).toContain("github.com");
    for (const url of [
      "javascript:alert(1)",
      "https://evil.example/oauth",
      "https://github.com/other",
      "https://user:secret@github.com/login/oauth/authorize",
    ])
      expect(() => authorizationAddress("github", url)).toThrow();
  });
});
