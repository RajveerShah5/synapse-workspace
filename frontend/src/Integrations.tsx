import { useState, useEffect } from "react";
import { request, type Evidence } from "./client";
import { Icon, Source } from "./icons";
import "./integrations.css";

type Provider = Evidence["provider"];
export type Health = {
  provider: Provider;
  status: "ready" | "pending" | "partial" | "failed";
  mode: "recording" | "repository" | "sandbox";
  included: boolean;
  expired: boolean;
  last_success_at: string | null;
  last_attempt_at: string | null;
};
export const labels = {
  ready: "Synced",
  pending: "Pending",
  partial: "More pages",
  failed: "Sync failed",
};
export const sources = {
  slack: "Slack",
  github: "GitHub",
  drive: "Google Drive",
  calendar: "Calendar",
  gmail: "Gmail",
  ledger: "Ledger",
  jira: "Jira",
  notion: "Notion",
};

function time(value: string | null) {
  return value
    ? new Date(value).toLocaleString("en-US", {
        month: "short",
        day: "numeric",
        year: "numeric",
        hour: "numeric",
        minute: "2-digit",
        timeZoneName: "short",
      })
    : "Never";
}

function recovery(source: Health) {
  if (source.expired)
    return "This snapshot is over 15 minutes old. Run a complete source sync to make evidence available again.";
  if (source.status === "ready") return null;
  if (source.status === "partial")
    return "Only part of the recording has loaded. Resume the import to make these records available.";
  if (source.status === "pending")
    return "The import is unfinished. Records stay hidden until the source is ready.";
  return source.mode === "recording"
    ? "The last page failed. Verify the recording and retry from the saved checkpoint."
    : "The source could not be refreshed. Verify access and retry the import.";
}

function Operations() {
  const [data, setData] = useState<{
    worker: { online: boolean; last_seen: string | null };
    workflows: {
      pending: number;
      overdue: number;
      needs_review: number;
      completed: number;
    };
  }>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    const reload = () =>
      request<NonNullable<typeof data>>("operations")
        .then((d) => {
          if (live) {
            setData(d);
            setFailed(false);
          }
        })
        .catch(() => {
          if (live) setFailed(true);
        });
    void reload();
    const timer = setInterval(reload, 10000);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, []);
  if (failed) return <p role="alert">Worker status unavailable.</p>;
  if (!data) return <p>Checking the worker…</p>;
  return (
    <section aria-label="Execution health">
      <div className="row source-title">
        <Icon name="workflows" />
        <h2>Workflow worker</h2>
        <span className={"health " + (data.worker.online ? "ready" : "failed")}>
          {data.worker.online ? "Online" : "Heartbeat overdue"}
        </span>
      </div>
      <p>Last heartbeat · {time(data.worker.last_seen)}</p>
      <dl>
        <div>
          <dt>My pending runs</dt>
          <dd>{data.workflows.pending}</dd>
        </div>
        <div>
          <dt>Completed</dt>
          <dd>{data.workflows.completed}</dd>
        </div>
        <div>
          <dt>Failed or stale</dt>
          <dd>{data.workflows.needs_review}</dd>
        </div>
      </dl>
      {!data.worker.online && (
        <div role="alert">
          Check the local worker. Approved jobs will stay queued until it
          resumes.
        </div>
      )}
      {data.workflows.overdue > 0 && (
        <div role="alert">
          {data.workflows.overdue} expired leases awaiting recovery.
        </div>
      )}
    </section>
  );
}
export function Integrations({
  health,
  items,
  view,
}: {
  health: Health[];
  items: Evidence[];
  view: (provider: Provider) => void;
}) {
  const [pending, confirm] = useState<Provider>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function setIncluded(provider: Provider, included: boolean) {
    setBusy(true);
    setError("");
    try {
      await request("sources/" + provider, { included });
      new BroadcastChannel("synapse-access").postMessage("scope");
      location.reload();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  return (
    <div className="page integrations">
      <div className="row">
        <h1>Integrations</h1>
        <button onClick={() => location.reload()}>
          <Icon name="refresh" size={15} />
          Refresh status
        </button>
      </div>
      <p>
        Choose the sources Synapse can use in your workspace. Your choices apply
        across sessions. Imports and other members’ access stay unchanged.
      </p>
      {error && <p role="alert">{error}</p>}
      {!health.length && (
        <p className="caution">No sources are available to this account yet.</p>
      )}
      {health.map((s) => {
        const provider = s.provider;
        const count = items.filter((i) => i.provider === provider).length;
        const message = recovery(s);
        return (
          <section key={provider} aria-label={sources[provider]}>
            <div className="row source-title">
              <Source provider={provider} />
              <h2>{sources[provider]}</h2>
              <span className={"health " + s.status}>
                {s.expired ? "Expired" : labels[s.status]}
              </span>
            </div>
            <p>
              {s.mode === "recording"
                ? "Synthetic recording"
                : s.mode === "sandbox"
                  ? "Private connector sandbox"
                  : "Private GitHub sandbox"}{" "}
              · Read only
            </p>
            <dl>
              <div>
                <dt>Visible records</dt>
                <dd>{s.included ? count : "Excluded"}</dd>
              </div>
              <div>
                <dt>Last attempt</dt>
                <dd>{time(s.last_attempt_at)}</dd>
              </div>
              <div>
                <dt>Last successful import</dt>
                <dd>{time(s.last_success_at)}</dd>
              </div>
            </dl>
            {message && (
              <div role="status" className="caution">
                {message}
              </div>
            )}
            {pending === provider ? (
              <div className="scope-confirm">
                <p>
                  Exclude {sources[provider]} from investigations, evidence and
                  meeting prep? Workflows that still need this source may become
                  stale.
                </p>
                <div className="row">
                  <button disabled={busy} onClick={() => confirm(undefined)}>
                    Cancel
                  </button>
                  <button
                    disabled={busy}
                    className="primary"
                    onClick={() => setIncluded(provider, false)}
                  >
                    Confirm exclusion
                  </button>
                </div>
              </div>
            ) : (
              <div className="row source-actions">
                {s.included && count > 0 && (
                  <button onClick={() => view(provider)}>
                    View evidence
                    <Icon name="right" size={14} />
                  </button>
                )}
                <button
                  disabled={busy}
                  onClick={() =>
                    s.included ? confirm(provider) : setIncluded(provider, true)
                  }
                >
                  {s.included
                    ? "Exclude from workspace"
                    : "Include in workspace"}
                </button>
              </div>
            )}
          </section>
        );
      })}
      <Operations />
    </div>
  );
}
