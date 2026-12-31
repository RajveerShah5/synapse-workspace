export type Fact = {
  predicate: string;
  confidence: number;
  object: string;
  canonical?: string;
  kind: "verified" | "inferred" | "uncertain";
  field: "author" | "body" | "external_id";
  start: number;
  end: number;
  valid_from: string | null;
  valid_to: string | null;
};
export type Evidence = {
  assertions: Fact[];
  id: string;
  title: string;
  body: string;
  author: string;
  revision: number;
  provider:
    | "github"
    | "slack"
    | "gmail"
    | "calendar"
    | "drive"
    | "ledger"
    | "jira"
    | "notion";
  external_id: string;
  location: string;
  occurred_at: string;
  source_updated_at: string;
  case_name: string;
};
let binding: string | null | undefined;
export function bindSession(id: string | null) {
  if (binding !== undefined && id !== binding) {
    location.reload();
    throw new Error("Session changed");
  }
  binding = id;
}
export async function request<T>(path: string, payload?: unknown): Promise<T> {
  const response = await fetch("/api/" + path, {
    method: payload ? "POST" : "GET",
    headers: {
      ...(binding ? { "X-Synapse-Session": binding } : {}),
      ...(payload
        ? { "Content-Type": "application/json", "X-Synapse-Action": "review" }
        : {}),
    },
    body: payload ? JSON.stringify(payload) : undefined,
  });
  if (response.status === 401 && !path.startsWith("session/")) {
    window.dispatchEvent(new Event("signed-out"));
  }
  const data = await response.json();
  if (!response.ok)
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Check the request and try again.",
    );
  return data;
}
