import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import VoiceActivities from "./VoiceActivities";
import type { VoiceActivity } from "./voice-activity";

const task = (id: string): VoiceActivity => ({
  id,
  kind: "task",
  action: "create",
  title: `Task ${id}`,
  status: "succeeded",
});
const advance = (ms: number) =>
  act(() => {
    vi.advanceTimersByTime(ms);
  });
const panel = () =>
  screen.queryByRole("complementary", { name: "Orbit activity" });

describe("activity panel auto-hide", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("keeps repair sign-in actions visible until the user can act", () => {
    render(
      <VoiceActivities
        items={[
          {
            id: "a".repeat(32),
            kind: "connection",
            action: "repair",
            title: "Google repair",
            status: "succeeded",
            result: {
              connections: [
                {
                  provider: "google",
                  status: "needs_sign_in",
                  message: "Google approval is required.",
                  action: "sign_in",
                },
              ],
            },
          },
        ]}
      />,
    );
    advance(30000);
    expect(
      screen.getByRole("button", { name: "Reconnect Google" }),
    ).toBeVisible();
    expect(panel()).toHaveTextContent("Connection repair results");
  });

  it("hides completely after eight seconds with no History button", () => {
    render(<VoiceActivities items={[task("one"), task("two")]} />);
    advance(7999);
    expect(panel()).toBeInTheDocument();
    advance(1);
    expect(panel()).not.toBeInTheDocument();
    expect(screen.queryByText("Task one")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("restarts the eight-second window when an activity changes", () => {
    const items = [task("one")];
    const view = render(<VoiceActivities items={items} />);
    advance(4000);
    view.rerender(<VoiceActivities items={[...items, task("two")]} />);
    advance(4000);
    expect(panel()).toBeInTheDocument();
    advance(3999);
    expect(panel()).toBeInTheDocument();
    advance(1);
    expect(panel()).not.toBeInTheDocument();
  });

  it("reappears for new activity after hiding and does not reset on unrelated renders", () => {
    const items = [task("one")];
    const view = render(<VoiceActivities items={items} />);
    advance(5000);
    view.rerender(<VoiceActivities items={items} />);
    advance(3000);
    expect(panel()).not.toBeInTheDocument();
    view.rerender(<VoiceActivities items={[...items, task("two")]} />);
    expect(panel()).toHaveTextContent("Task two");
    advance(8000);
    expect(panel()).not.toBeInTheDocument();
  });

  it("clears timers when starting an empty session or unmounting", () => {
    const view = render(<VoiceActivities items={[task("one")]} />);
    expect(vi.getTimerCount()).toBe(1);
    view.rerender(<VoiceActivities items={[]} />);
    expect(vi.getTimerCount()).toBe(0);
    expect(
      screen.queryByRole("button", { name: "Show session activity history" }),
    ).not.toBeInTheDocument();
    view.rerender(<VoiceActivities items={[task("two")]} />);
    view.unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe("discovery results", () => {
  afterEach(cleanup);
  it("labels exact and close repository names and shows actual search keywords", () => {
    render(
      <VoiceActivities
        items={[
          {
            id: "a".repeat(32),
            kind: "github",
            action: "search",
            title: "Repository search · practic",
            status: "succeeded",
            result: {
              query: "practic",
              count: 2,
              search_complete: true,
              items: [
                { title: "owner/practic", match_type: "exact" },
                { title: "owner/practice-project", match_type: "partial" },
              ],
            },
          },
        ]}
      />,
    );
    expect(screen.getByLabelText("Orbit activity")).toHaveTextContent(
      "2 matching repositories",
    );
    expect(screen.getByText("Exact name")).toBeVisible();
    expect(screen.getByText("Partial name")).toBeVisible();
    expect(screen.getByText("owner/practice-project")).toBeVisible();
    expect(screen.getByText("practic")).toBeVisible();
  });
  it("does not claim no repositories exist when search coverage is incomplete", () => {
    render(
      <VoiceActivities
        items={[
          {
            id: "b".repeat(32),
            kind: "github",
            action: "search",
            title: "Repository search · practic",
            status: "succeeded",
            result: {
              query: "practic",
              count: 0,
              items: [],
              search_complete: false,
            },
          },
        ]}
      />,
    );
    expect(screen.getByLabelText("Orbit activity")).toHaveTextContent(
      "Search incomplete",
    );
    expect(screen.getByText(/Search coverage is incomplete/)).toBeVisible();
    expect(screen.queryByText(/No matching repositories/)).toBeNull();
  });
});
