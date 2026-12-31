import { useState, useEffect, useRef } from "react";
import { Icon, Source } from "./icons";
import { request } from "./client";
import "./overview.css";

type Control = {
  kind: "approve" | "read" | "acknowledge" | "mute";
  fingerprint: string;
  version: number;
  enabled: boolean;
  changed_at: string | null;
};
type RecordRef = {
  id: string;
  title: string;
  provider: string;
  revision: number;
  author: string;
  updated: string;
  teams: string[];
  contacts: string[];
  statuses: string[];
  dependencies: string[];
  decisions: string[];
  quote: string;
  read: Control;
};
type Project = {
  case_name: string;
  teams: string[];
  contacts: string[];
  sources: number;
  blocked: number;
  approval: Control;
  records: RecordRef[];
};
type Signal = {
  label: string;
  title: string;
  case_name: string;
  next: string;
  source: string;
  revision: number;
  control: Control;
};
type Data = {
  role: string;
  projects: Project[];
  alerts: Signal[];
  settings: Record<string, { label: string; control: Control }>;
};

export function useOverview(scope: string) {
  const [data, setData] = useState<Data>();
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const sequence = useRef(0);
  async function reload() {
    const n = ++sequence.current;
    try {
      const latest = await request<Data>("overview");
      if (n === sequence.current) {
        setData(latest);
        setFailed(false);
      }
    } catch {
      if (n === sequence.current) {
        setData(undefined);
        setFailed(true);
      }
    }
  }
  useEffect(() => {
    setData(undefined);
    void reload();
    const refresh = () => {
      if (!document.hidden) void reload();
    };
    const timer = setInterval(refresh, 30000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      sequence.current++;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [scope]);
  async function toggle(c: Control) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await request("overview", {
        kind: c.kind,
        fingerprint: c.fingerprint,
        version: c.version,
        enabled: !c.enabled,
      });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      await reload();
      setBusy(false);
    }
  }
  return { data, failed, busy, error, toggle, reload };
}

const date = (s: string) =>
  new Date(s).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });

export function Overview({
  state,
  open,
}: {
  state: ReturnType<typeof useOverview>;
  open: (id: string) => void;
}) {
  const { data, failed, error, busy, toggle } = state;
  const [view, setView] = useState("Alerts");
  const [seen, setSeen] = useState(false);
  const [focus, choose] = useState("");
  if (!data)
    return (
      <div className="empty">
        {failed ? (
          <button onClick={state.reload}>Retry overview</button>
        ) : (
          "Checking the latest evidence…"
        )}
      </div>
    );
  const pending = data.alerts.filter((a) => !a.control.enabled);
  const signals = seen ? data.alerts : pending;
  const project =
    data.projects.find((p) => p.case_name === focus) ?? data.projects[0];
  const complete = project?.records.filter((r) => r.read.enabled).length;
  const tabs = ["Alerts", "Project status", "Onboarding"];
  return (
    <div className="page overview">
      <h1>Overview</h1>
      <div className="overview-nav">
        {tabs.map((t) => (
          <button key={t} aria-pressed={view === t} onClick={() => setView(t)}>
            {t}
            {t === "Alerts" && <span>{pending.length}</span>}
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      {view === "Alerts" ? (
        <div className="alert-layout">
          <div>
            <div className="alert-head row">
              <h3>Needs attention</h3>
              <label>
                <input
                  type="checkbox"
                  checked={seen}
                  onChange={(e) => setSeen(e.target.checked)}
                />{" "}
                Show acknowledged
              </label>
            </div>
            {!signals.length && <p>No alerts match your current settings.</p>}
            {signals.map((a) => (
              <section className="signal" key={a.control.fingerprint}>
                <div className="row">
                  <span className={a.control.enabled ? "done" : "flag"}>
                    {a.control.enabled ? "Acknowledged" : a.label}
                  </span>
                  <small>{a.case_name}</small>
                </div>
                <h3>{a.title}</h3>
                <p>{a.next}</p>
                <div className="signal-actions row">
                  <button onClick={() => open(a.source)}>
                    Inspect revision {a.revision}
                    <Icon name="right" size={14} />
                  </button>
                  <button disabled={busy} onClick={() => toggle(a.control)}>
                    {a.control.enabled ? "Reopen" : "Acknowledge"}
                  </button>
                </div>
              </section>
            ))}
          </div>
          <section className="rule-settings">
            <h3>Alert preferences</h3>
            <p>In this workspace only. A new revision can reopen an alert.</p>
            {Object.values(data.settings).map((s) => (
              <label key={s.label}>
                <input
                  type="checkbox"
                  checked={!s.control.enabled}
                  disabled={busy}
                  onChange={() => toggle(s.control)}
                />
                {s.label}
              </label>
            ))}
          </section>
        </div>
      ) : !project ? (
        <p>No accessible projects.</p>
      ) : (
        <>
          <select
            aria-label="Project"
            value={project.case_name}
            onChange={(e) => choose(e.target.value)}
          >
            {data.projects.map((p) => (
              <option key={p.case_name}>{p.case_name}</option>
            ))}
          </select>
          {view === "Project status" ? (
            <>
              <div className="report-header">
                <div>
                  <small>Records marked blocked</small>
                  <strong>
                    {project.blocked} of {project.sources}
                  </strong>
                </div>
                <div>
                  <small>Teams</small>
                  <strong>{project.teams.join(", ") || "Unconfirmed"}</strong>
                </div>
                <div>
                  <small>Assignees</small>
                  <strong>
                    {project.contacts.join(", ") || "Unconfirmed"}
                  </strong>
                </div>
              </div>
              {project.records.map((r) => (
                <section className="status-entry" key={r.id}>
                  <button onClick={() => open(r.id)}>
                    <Source provider={r.provider} />
                    {r.title}
                    <Icon name="right" size={14} />
                  </button>
                  <small>
                    {[
                      date(r.updated),
                      "v" + r.revision,
                      ...r.statuses,
                      ...r.teams,
                      ...r.dependencies.map((d) => "Depends on " + d),
                    ].join(" · ")}
                  </small>
                  <p>{r.decisions.length ? r.decisions.join(" ") : r.quote}</p>
                </section>
              ))}
              <div className="review-status row">
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => toggle(project.approval)}
                >
                  {project.approval.enabled
                    ? "Withdraw approval"
                    : "Approve private report"}
                </button>
                {project.approval.enabled ? (
                  <span className="done" role="status">
                    Approved · {date(project.approval.changed_at!)}
                  </span>
                ) : (
                  <small>
                    Only you can see this approval. Nothing will be sent.
                  </small>
                )}
              </div>
            </>
          ) : (
            <>
              <h3>Getting started · {data.role}</h3>
              <p>
                Review the decisions and reports for this project. Revised
                sources return to your reading list.
              </p>
              <div className="row progress">
                <progress value={complete} max={project.sources} />
                {complete} of {project.sources} reviewed
              </div>
              {project.records.map((r) => (
                <section className="reading" key={r.id}>
                  <input
                    type="checkbox"
                    aria-label={"Reviewed " + r.title}
                    disabled={busy}
                    checked={r.read.enabled}
                    onChange={() => toggle(r.read)}
                  />
                  <div>
                    <button onClick={() => open(r.id)}>
                      {r.title}
                      <Icon name="right" size={14} />
                    </button>
                    <small>
                      {r.decisions.length
                        ? "Review the latest decision"
                        : r.dependencies.length
                          ? "Trace the dependencies"
                          : r.provider === "github"
                            ? "Check status and ownership"
                            : "Read the team update"}{" "}
                      · {r.contacts.join(", ") || r.author} · Revision{" "}
                      {r.revision}
                    </small>
                  </div>
                </section>
              ))}
            </>
          )}
        </>
      )}
    </div>
  );
}
