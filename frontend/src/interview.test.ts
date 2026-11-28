import { describe, expect, it } from "vitest";
import { readInterviewStatus } from "./interview";

const state = {
  enabled: true,
  category: "technical",
  difficulty: "hard",
  wait_seconds: 10,
  question_count: 3,
};
const read = (value: unknown) =>
  readInterviewStatus(new TextEncoder().encode(JSON.stringify(value)));
describe("interview status packets", () => {
  it("accepts only bounded status fields and drops unused content", () => {
    expect(read({ ...state, private_data: "ignored" })).toEqual(state);
  });
  it.each([
    { enabled: "true" },
    { category: "command" },
    { difficulty: "anything" },
    { wait_seconds: 100 },
    { question_count: -1 },
  ])("rejects malformed state", (override) => {
    expect(read({ ...state, ...override })).toBeUndefined();
  });
});
