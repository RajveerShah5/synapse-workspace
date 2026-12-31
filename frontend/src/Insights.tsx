import { useEffect, useState } from "react";
import { request, type Evidence } from "./client";
import "./insights.css";

type Entry = {
  id: string;
  question: string;
  topic: string | null;
  created_at: string;
  outcome: string | null;
};
export type Analysis = {
  teams: string[];
  decisions: number;
  totals: {
    previous: string;
    current: string;
    start: number;
    end: number;
    change: number;
    percent: string | null;
  } | null;
};
const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});
const month = (s: string) =>
  new Date(s + "-01T12:00:00Z").toLocaleDateString("en-US", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
export function Snapshot({ data }: { data: Analysis }) {
  const t = data.totals;
  return (
    <section aria-label="Project summary" className="snapshot">
      {t && (
        <>
          <h3>Recognized revenue</h3>
          {[
            [month(t.previous), t.start],
            [month(t.current), t.end],
          ].map(([label, value]) => (
            <div className="amount" key={label}>
              <span>{label}</span>
              <div>
                <i
                  style={{
                    width:
                      (100 * Number(value)) / Math.max(1, t.start, t.end) + "%",
                  }}
                />
              </div>
              <strong>{usd.format(Number(value))}</strong>
            </div>
          ))}
          <p className="delta">
            {t.change === 0
              ? "No change"
              : (t.change < 0 ? "Down " : "Up ") +
                usd.format(Math.abs(t.change))}{" "}
            {t.percent !== null && "(" + Math.abs(Number(t.percent)) + "%)"}
          </p>
        </>
      )}
      <div className="who">
        <span>Teams involved</span>
        <strong>{data.teams.join(" · ") || "Unconfirmed"}</strong>
      </div>
      <div className="who">
        <span>Current decision statements</span>
        <strong>{data.decisions}</strong>
      </div>
    </section>
  );
}

export function Questions({
  question,
  topic,
  sources,
  restore,
  children,
  busy,
}: {
  children: React.ReactNode;
  question: string;
  topic?: string;
  sources: Evidence[];
  restore: (q: Entry) => void;
  busy: boolean;
}) {
  const [entries, set] = useState<Entry[]>([]);
  const [error, fail] = useState("");
  const [pending, wait] = useState(false);
  const [opened, open] = useState(false);
  const [reviewOnly, review] = useState(false);
  const [confirm, ask] = useState(false);
  const [saved, mark] = useState("");
  useEffect(() => {
    mark("");
  }, [question, sources]);
  useEffect(() => {
    let live = true;
    request<Entry[]>("history")
      .then((data) => {
        if (live) set(data);
      })
      .catch(() => {
        if (live) fail("Could not load saved questions.");
      });
    return () => {
      live = false;
    };
  }, []);
  async function update(path: string, body: unknown) {
    wait(true);
    fail("");
    try {
      const result = await request<{ id?: string }>("history" + path, body);
      if (result.id) {
        mark(result.id);
        open(true);
      }
      if (path.endsWith("/remove") || path === "/clear") mark("");
      ask(false);
      set(await request<Entry[]>("history"));
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <div className="saved-questions">
      <div className="q-actions">
        <button aria-expanded={opened} onClick={() => open(!opened)}>
          Saved questions ({entries.length}) {opened ? "−" : "+"}
        </button>
        {sources.length > 0 && (
          <button
            disabled={busy || pending || !!saved}
            onClick={() =>
              update("", {
                question,
                sources: Object.fromEntries(
                  sources.map((s) => [s.id, s.revision]),
                ),
                topic,
              })
            }
          >
            {saved ? "Saved privately" : "Save question"}
          </button>
        )}
        {children}
      </div>
      {opened && (
        <div className="q-list">
          <p>
            Private for 30 days. Reopen a question to run it again with current
            access. Rate the result to flag examples for review.
          </p>
          <div className="q-actions">
            <label>
              <input
                type="checkbox"
                checked={reviewOnly}
                onChange={(e) => review(e.target.checked)}
              />{" "}
              Needs review (
              {
                entries.filter(
                  (q) =>
                    q.outcome === "incomplete" || q.outcome === "incorrect",
                ).length
              }
              )
            </label>
            {confirm ? (
              <>
                <span>Delete all saved questions, including hidden ones?</span>
                <button disabled={pending} onClick={() => update("/clear", {})}>
                  Delete all
                </button>
                <button onClick={() => ask(false)}>Cancel</button>
              </>
            ) : (
              <button onClick={() => ask(true)}>Clear history</button>
            )}
          </div>
          {entries
            .filter(
              (q) =>
                !reviewOnly ||
                q.outcome === "incomplete" ||
                q.outcome === "incorrect",
            )
            .map((q) => (
              <div className="q-entry" key={q.id}>
                <button
                  disabled={busy || pending}
                  onClick={() => {
                    restore(q);
                    open(false);
                  }}
                >
                  {q.question}
                </button>
                <select
                  aria-label={"Rate " + q.question}
                  disabled={pending}
                  value={q.outcome || ""}
                  onChange={(e) =>
                    update("/" + q.id, { outcome: e.target.value || null })
                  }
                >
                  <option value="">Rate answer</option>
                  <option value="helpful">Helpful</option>
                  <option value="incorrect">Incorrect</option>
                  <option value="incomplete">Incomplete</option>
                </select>
                <button
                  disabled={pending}
                  onClick={() => update("/" + q.id + "/remove", {})}
                >
                  Remove
                </button>
              </div>
            ))}
        </div>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
