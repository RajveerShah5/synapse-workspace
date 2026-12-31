import { useEffect, useState } from "react";
import { request } from "./client";

type Run = {
  id: string;
  revision: number;
  digest: string;
  destination?: string;
  body?: string;
  created_at: string;
  updated_at: string;
  state: string;
  attempts: number;
  reason?: string;
  receipt?: string;
  evidence: Record<string, number>;
  history: {
    action: string;
    actor: string;
    revision: number;
    recorded_at: string;
  }[];
};
const status: Record<string, string> = {
  review: "Needs approval",
  approved: "Queued",
  executing: "Executing",
  retry: "Retry scheduled",
  completed: "Completed",
  rejected: "Rejected",
  cancelled: "Cancelled",
  failed: "Failed",
  stale: "Needs investigation",
};

function Review({ run, refresh }: { run: Run; refresh: () => void }) {
  const [body, setBody] = useState(run.body ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const changed = body !== run.body;
  async function decide(action: string) {
    setBusy(true);
    setError("");
    try {
      await request("workflows/" + run.id, {
        action,
        digest: run.digest,
        revision: run.revision,
        ...(action === "edit" ? { body } : {}),
      });
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (!run.body) return <div className="review">{run.reason}</div>;
  const editable = ["review", "approved", "retry"].includes(run.state);
  return (
    <div className="review">
      <div className="row">
        <strong>Issue comment</strong>
        <span className={"badge " + run.state}>{status[run.state]}</span>
      </div>
      <h2>Escalate to Platform</h2>
      <p className="mono">{run.destination}</p>
      <p>
        Posts one internal comment to the local simulator. Only Maya and Sarah
        are in the intended audience. No customer notification.
      </p>
      <h3>Supporting evidence</h3>
      <div className="refs">
        {Object.entries(run.evidence).map(([id, v]) => (
          <a key={id} target="_blank" rel="noreferrer" href={"/#" + id}>
            {id} · v{v}
          </a>
        ))}
      </div>
      <h3>Comment · revision {run.revision}</h3>
      <textarea
        aria-label="Comment"
        readOnly={!editable}
        value={body}
        maxLength={2000}
        onChange={(e) => setBody(e.target.value)}
      />
      {error && <p role="alert">{error}</p>}
      {editable && (
        <div className="controls">
          {changed ? (
            <button
              className="primary"
              disabled={busy || !body.trim()}
              onClick={() => decide("edit")}
            >
              Save new revision
            </button>
          ) : (
            run.state === "review" && (
              <button
                className="primary"
                disabled={busy}
                onClick={() => decide("approve")}
              >
                Approve and post to sandbox
              </button>
            )
          )}
          {run.state === "review" && (
            <button disabled={busy} onClick={() => decide("reject")}>
              Reject
            </button>
          )}
          <button disabled={busy} onClick={() => decide("cancel")}>
            Cancel workflow
          </button>
        </div>
      )}
      {run.reason && <p>{run.reason}</p>}
      {run.receipt && <p className="mono">Tracker receipt · {run.receipt}</p>}
      <section>
        <h3>
          Execution history · {run.attempts}{" "}
          {run.attempts === 1 ? "attempt" : "attempts"}
        </h3>
        {run.history.map((h, i) => (
          <div className="history" key={i}>
            <strong>{h.action}</strong>
            <span>
              {h.actor} · v{h.revision}
            </span>
            <time>{new Date(h.recorded_at).toLocaleTimeString()}</time>
          </div>
        ))}
      </section>
    </div>
  );
}

export function Workflows({ initial }: { initial: string }) {
  const [runs, setRuns] = useState<Run[]>();
  const [selected, setSelected] = useState(initial);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const data = await request<Run[]>("workflows");
        if (active) {
          setRuns(data);
          setError("");
        }
      } catch (e) {
        if (active) {
          setRuns(undefined);
          setError((e as Error).message);
        }
      }
    }
    load();
    const timer = setInterval(load, 1800);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [refresh]);
  const current = runs?.find((r) => r.id === selected) ?? runs?.[0];
  return (
    <div className="page">
      <h1>Workflows</h1>
      {error && <p role="alert">{error}</p>}
      {runs?.length === 0 && (
        <p>
          No workflows yet. Prepare an escalation from an investigation to start
          a review.
        </p>
      )}
      {current && (
        <div className="jobs">
          <select
            className="job-picker"
            aria-label="Select workflow"
            value={current.id}
            onChange={(event) => setSelected(event.target.value)}
          >
            {runs?.map((run) => (
              <option key={run.id} value={run.id}>
                {status[run.state]} ·{" "}
                {new Date(run.created_at).toLocaleString()}
              </option>
            ))}
          </select>
          <div className="job-list">
            {runs?.map((r) => (
              <button
                className="job"
                key={r.id}
                aria-pressed={r.id === current.id}
                onClick={() => setSelected(r.id)}
              >
                <strong>
                  {r.body ? "Platform escalation" : "Restricted workflow"}
                </strong>
                <small>{new Date(r.created_at).toLocaleString()}</small>
                <span className={"badge " + r.state}>{status[r.state]}</span>
              </button>
            ))}
          </div>
          <Review
            run={current}
            key={current.id + current.revision + current.state}
            refresh={() => setRefresh((x) => x + 1)}
          />
        </div>
      )}
    </div>
  );
}
