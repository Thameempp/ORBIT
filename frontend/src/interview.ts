export const CONTROL_TOPIC = "orbit.controls";
export const INTERVIEW_TOPIC = "orbit.interview";
export interface InterviewStatus {
  enabled: boolean;
  category:
    "personal" | "project" | "technical" | "concept" | "logical" | "behavioral";
  difficulty: "easy" | "medium" | "hard";
  wait_seconds: number;
  question_count: number;
}
export function readInterviewStatus(
  payload: Uint8Array,
): InterviewStatus | undefined {
  if (payload.byteLength > 2048) return;
  try {
    const value = JSON.parse(new TextDecoder().decode(payload));
    if (
      !value ||
      typeof value !== "object" ||
      typeof value.enabled !== "boolean" ||
      ![
        "personal",
        "project",
        "technical",
        "concept",
        "logical",
        "behavioral",
      ].includes(value.category) ||
      !["easy", "medium", "hard"].includes(value.difficulty) ||
      !Number.isInteger(value.wait_seconds) ||
      value.wait_seconds < 7 ||
      value.wait_seconds > 10 ||
      !Number.isInteger(value.question_count) ||
      value.question_count < 0 ||
      value.question_count > 1000
    )
      return;
    return {
      enabled: value.enabled,
      category: value.category,
      difficulty: value.difficulty,
      wait_seconds: value.wait_seconds,
      question_count: value.question_count,
    };
  } catch {
    return;
  }
}
