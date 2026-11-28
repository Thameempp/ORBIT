import { describe, expect, it } from "vitest";
import {
  applyVoiceActivity,
  readVoiceActivity,
  type VoiceActivity,
} from "./voice-activity";

const event = {
  id: "a".repeat(32),
  kind: "email",
  action: "list",
  title: "Inbox",
  status: "succeeded",
};
const parse = (value: unknown) =>
  readVoiceActivity(new TextEncoder().encode(JSON.stringify(value)));

describe("private voice result packets", () => {
  it("preserves server timestamps after reconnecting and allows a real completion to resolve an uncertain action", () => {
    const restored = parse({ ...event, started_at: 1000, finished_at: 2000 });
    expect(applyVoiceActivity([], restored!, 9999)[0]).toMatchObject({
      started_at: 1000,
      finished_at: 2000,
    });
    const uncertain = { ...restored!, status: "uncertain" as const };
    expect(
      applyVoiceActivity([uncertain], { ...restored!, status: "running" }),
    ).toEqual([uncertain]);
    expect(
      applyVoiceActivity([uncertain], { ...restored!, finished_at: 3000 })[0],
    ).toMatchObject({ status: "succeeded", finished_at: 3000 });
  });
  it("retains every activity in the session and keeps its original time when completed", () => {
    let history: VoiceActivity[] = [];
    for (let index = 0; index < 10; index++) {
      history = applyVoiceActivity(
        history,
        {
          id: index.toString(16).padStart(32, "0"),
          kind: "task",
          action: "create",
          title: `Task ${index}`,
          status: "running",
        },
        1000 + index,
      );
    }
    expect(history).toHaveLength(10);
    expect(history[0].title).toBe("Task 0");
    const final = { ...history[0], status: "succeeded" as const };
    history = applyVoiceActivity(history, final, 2000);
    expect(history).toHaveLength(10);
    expect(history[0]).toMatchObject({
      started_at: 1000,
      finished_at: 2000,
      status: "succeeded",
    });
    expect(applyVoiceActivity(history, final, 3000)).toBe(history);
    expect(history[0].finished_at).toBe(2000);
  });
  it("accepts bounded results and removes fields not used by the UI", () => {
    const parsed = parse({
      ...event,
      result: {
        count: 1,
        items: [{ title: "Review", id: "private-id", unread: true }],
        secret: "omitted",
      },
    });
    expect(parsed?.result?.items?.[0].title).toBe("Review");
    expect(parsed?.result?.items?.[0]).not.toHaveProperty("id");
    expect(parsed?.result).not.toHaveProperty("secret");
  });
  it.each([
    { count: 1, items: [{ title: "x".repeat(241) }] },
    { count: 0, items: [{ title: "Review" }] },
    { count: 1, items: [{ title: "Review", unread: "yes" }] },
    { count: 1, items: [{ title: "Review" }], body: "x".repeat(2401) },
    {
      count: 13,
      items: Array.from({ length: 13 }, () => ({ title: "Review" })),
    },
  ])("rejects malformed or oversized result data", (result) => {
    expect(parse({ ...event, result })).toBeUndefined();
  });
});

describe("discovery packet metadata", () => {
  const search = {
    id: "b".repeat(32),
    kind: "github",
    action: "search",
    title: "Repository search",
    status: "succeeded",
  };
  it("retains actual match types and incomplete coverage", () => {
    expect(
      parse({
        ...search,
        result: {
          query: "practic",
          count: 1,
          search_complete: false,
          items: [{ title: "owner/practice", match_type: "partial" }],
        },
      })?.result,
    ).toMatchObject({
      search_complete: false,
      items: [{ match_type: "partial" }],
    });
  });
  it.each(["guaranteed", ["exact"], 1])(
    "rejects malformed match labels %s",
    (match_type) => {
      expect(
        parse({
          ...search,
          result: {
            count: 1,
            items: [{ title: "owner/practice", match_type }],
          },
        }),
      ).toBeUndefined();
    },
  );
});
