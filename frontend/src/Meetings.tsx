import { useEffect, useState } from "react";
import { request } from "./client";
import { Icon, Source } from "./icons";
import "./meetings.css";

type Topic = {
  id: string;
  title: string;
  provider: string;
  revision: number;
  author: string;
  updated_at: string;
  owners: string[];
  statuses: string[];
  question: string;
  quote: string;
};
type Plan = {
  case_name: string;
  revision: number;
  evidence: Record<string, number>;
  selected: string[];
  saved_at: string | null;
  stale: boolean;
  topics: Topic[];
};

function Agenda({ plan, open }: { plan: Plan; open: (id: string) => void }) {
  const [selected, choose] = useState(plan.selected);
  const [version, setVersion] = useState(plan.revision);
  const [saved, setSaved] = useState(!!plan.saved_at);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const topics = selected.map((id) => plan.topics.find((t) => t.id === id)!);
  function change(ids: string[]) {
    choose(ids);
    setSaved(false);
  }
  async function save() {
    setBusy(true);
    setError("");
    try {
      const result = await request<{ revision: number }>("briefs", {
        case_name: plan.case_name,
        evidence: plan.evidence,
        revision: version,
        selected,
      });
      setVersion(result.revision);
      setSaved(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="meeting-layout">
      <div className="agenda">
        <div className="meeting-title row">
          <h3>Discussion agenda</h3>
          <span className="row">
            <Icon name="lock" size={14} />
            Only you
          </span>
        </div>
        {plan.stale && version === plan.revision && (
          <p role="alert">
            The available evidence changed. Review these new suggestions before
            saving.
          </p>
        )}
        {!topics.length && (
          <p>Select at least one topic to prepare an agenda.</p>
        )}
        {topics.map((t, index) => (
          <div className="agenda-topic" key={t.id}>
            <div className="row">
              <b>{index + 1}</b>
              <strong>{t.question}</strong>
            </div>
            <blockquote>{t.quote}</blockquote>
            {(t.owners.length > 0 || t.statuses.length > 0) && (
              <p>{[...t.statuses, ...t.owners].join(" · ")}</p>
            )}
            <button onClick={() => open(t.id)}>
              <Source provider={t.provider} />
              {t.title}
              <Icon name="right" size={14} />
            </button>
            <small>
              {t.author} ·{" "}
              {new Date(t.updated_at).toLocaleDateString("en-US", {
                timeZone: "UTC",
                month: "short",
                day: "numeric",
                year: "numeric",
              })}{" "}
              · Revision {t.revision}
            </small>
          </div>
        ))}
      </div>
      <div className="meeting-controls">
        <h3>Choose topics</h3>
        <p>Topics follow the order you select them.</p>
        {plan.topics.map((t) => (
          <label key={t.id}>
            <input
              type="checkbox"
              checked={selected.includes(t.id)}
              disabled={
                busy || (!selected.includes(t.id) && selected.length >= 12)
              }
              onChange={(e) =>
                change(
                  e.target.checked
                    ? [...selected, t.id]
                    : selected.filter((id) => id !== t.id),
                )
              }
            />
            {t.title}
          </label>
        ))}
        {error && <p role="alert">{error}</p>}
        {saved ? (
          <div role="status" className="row">
            <Icon name="check" />
            Private agenda saved · v{version}
          </div>
        ) : (
          <button
            className="primary"
            onClick={save}
            disabled={!selected.length || busy}
          >
            {busy ? "Saving…" : "Save private agenda"}
          </button>
        )}
      </div>
    </div>
  );
}

export function Meetings({ open }: { open: (id: string) => void }) {
  const [plans, setPlans] = useState<Plan[]>();
  const [failed, setFailed] = useState(false);
  const [current, select] = useState("");
  useEffect(() => {
    request<Plan[]>("briefs")
      .then(setPlans)
      .catch(() => setFailed(true));
  }, []);
  const plan = plans?.find((p) => p.case_name === current) ?? plans?.[0];
  return (
    <div className="page meetings">
      <h1>Meeting prep</h1>
      {failed ? (
        <p role="alert">Couldn’t load the agendas. Refresh to try again.</p>
      ) : !plans ? (
        <p>Preparing topics…</p>
      ) : !plan ? (
        <p>No current evidence to discuss.</p>
      ) : (
        <>
          <select
            aria-label="Meeting case"
            value={plan.case_name}
            onChange={async (e) => {
              const next = e.target.value;
              try {
                const latest = await request<Plan[]>("briefs");
                setPlans(latest);
                select(next);
              } catch {
                setFailed(true);
              }
            }}
          >
            {plans.map((p) => (
              <option key={p.case_name}>{p.case_name}</option>
            ))}
          </select>
          <Agenda key={plan.case_name} plan={plan} open={open} />
        </>
      )}
    </div>
  );
}
