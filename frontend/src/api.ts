export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      ...options,
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-Orbit-Request": "web",
        ...options.headers,
      },
    });
  } catch {
    throw new ApiError(
      "Orbit is unreachable. Check that the backend is running, then try again.",
      0,
    );
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail
              .map(
                (item: { loc?: string[]; msg?: string }) =>
                  `${item.loc?.slice(1).join(" ") || "Request"}: ${item.msg}`,
              )
              .join(". ")
          : "Something went wrong. Please try again.";
    throw new ApiError(message, response.status);
  }
  return data as T;
}

export const post = <T>(
  path: string,
  body: unknown,
  headers?: Record<string, string>,
) => api<T>(path, { method: "POST", body: JSON.stringify(body), headers });
export const patch = <T>(path: string, body: unknown) =>
  api<T>(path, { method: "PATCH", body: JSON.stringify(body) });
export const qs = (
  values: Record<string, string | number | boolean | null | undefined>,
) => {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values))
    if (value !== undefined && value !== null && value !== "")
      params.set(key, String(value));
  return params.size ? `?${params}` : "";
};

/** One key per intent: retries retain their key, edited payloads get a new one. */
export function createCallIntent() {
  let fingerprint = "";
  let key = "";
  return (payload: unknown) => {
    const next = JSON.stringify(payload);
    if (next !== fingerprint || !key) {
      fingerprint = next;
      key = crypto.randomUUID();
    }
    return key;
  };
}
