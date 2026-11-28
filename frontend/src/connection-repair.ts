export type ConnectionProvider = "google" | "github" | "voice";
export type RepairTarget = ConnectionProvider | "all";
export interface ConnectionReport {
  provider: ConnectionProvider;
  status:
    | "connected"
    | "needs_sign_in"
    | "needs_setup"
    | "action_required"
    | "unavailable"
    | "configuration_checked";
  message: string;
  action: "sign_in" | "open_connections" | null;
}
export interface RepairResult {
  success: boolean;
  connections: ConnectionReport[];
  note: string;
}

export function readConnectionReports(
  value: unknown,
): ConnectionReport[] | undefined {
  if (!Array.isArray(value) || value.length > 3) return;
  const seen = new Set<string>();
  const result: ConnectionReport[] = [];
  for (const item of value) {
    if (
      !item ||
      typeof item !== "object" ||
      !["google", "github", "voice"].includes(item.provider) ||
      seen.has(item.provider) ||
      ![
        "connected",
        "needs_sign_in",
        "needs_setup",
        "action_required",
        "unavailable",
        "configuration_checked",
      ].includes(item.status) ||
      typeof item.message !== "string" ||
      item.message.length > 1000 ||
      ![null, "sign_in", "open_connections"].includes(item.action) ||
      (item.action === "sign_in" &&
        (item.provider === "voice" || item.status !== "needs_sign_in"))
    )
      return;
    seen.add(item.provider);
    result.push({
      provider: item.provider,
      status: item.status,
      message: item.message,
      action: item.action,
    });
  }
  return result;
}

export function authorizationAddress(
  provider: "google" | "github",
  value: string,
) {
  const url = new URL(value);
  const origin =
    provider === "google"
      ? "https://accounts.google.com"
      : "https://github.com";
  if (
    url.origin !== origin ||
    url.username ||
    url.password ||
    (provider === "github" && url.pathname !== "/login/oauth/authorize")
  )
    throw new Error("The provider returned an invalid sign-in address.");
  return url.href;
}
