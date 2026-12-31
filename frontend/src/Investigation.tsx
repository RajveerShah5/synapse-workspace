import { ChatGPT, Usage } from "./ChatGPT";
import { useEffect, useState, useRef } from "react";
import { request, type Evidence } from "./client";
import { Questions, Snapshot, type Analysis } from "./Insights";
import { Icon, Source } from "./icons";

type Result = Evidence & { score: number };
type Finding = {
  label: string;
  text: string;
  source: string;
  quote: string;
  start: number;
  end: number;
  field: string;
};
type Answer = {
  findings: Finding[];
  analysis?: Analysis;
  sources: Result[];
  uncertainty: string[];
  can_draft: boolean;
  recommendation?: string;
  trace: {
    steps: string[];
    retrieval: string;
    retrieval_ms: number;
    total_ms: number;
    openai_attempts?: number;
    chatgpt_plan?: boolean;
    chatgpt_error?: string;
    planning?: {
      mode: string;
      ms: number;
      name?: string;
      input_tokens?: number;
      output_tokens?: number;
    };
    model?: {
      error?: string;
      name: string;
      input_tokens: number;
      output_tokens: number;
    };
    embedding: string | null;
  };
};
type Selection = {
  source: Result;
  span?: { field: string; start: number; end: number };
};
type Props = { items: Evidence[]; onDraft: (id: string) => void };

function SourcePanel({
  selection,
  close,
}: {
  selection: Selection;
  close: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const { source: s, span } = selection;
  const [mark, setMark] = useState(span);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  function render(field: "body" | "author" | "external_id") {
    const parts = Array.from(s[field]);
    if (mark?.field !== field) return s[field];
    return (
      <>
        {parts.slice(0, mark.start)}
        <mark>{parts.slice(mark.start, mark.end)}</mark>
        {parts.slice(mark.end)}
      </>
    );
  }
  return (
    <dialog ref={ref} onClose={close} className="citation">
      <div className="row">
        <Source provider={s.provider} />
        {s.location} · {render("external_id")}
        <button onClick={() => ref.current?.close()}>Close</button>
      </div>
      <h2>{s.title}</h2>
      <small>
        {render("author")} · Revision {s.revision} ·{" "}
        {new Date(s.source_updated_at).toLocaleString()}
      </small>
      <div className="body">{render("body")}</div>
      <section>
        <h3>Relationships</h3>
        {s.assertions.map((edge, i) => (
          <button className="edge" key={i} onClick={() => setMark(edge)}>
            <span>
              {edge.predicate} <strong>{edge.object}</strong>
              {edge.valid_from && " from " + edge.valid_from}
              {edge.valid_to && " until " + edge.valid_to}
            </span>
            <small>
              {edge.kind} · {edge.confidence.toFixed(2)}
            </small>
          </button>
        ))}
        <small>
          Choose a relationship to locate its evidence. Scores are rule weights.
        </small>
      </section>
    </dialog>
  );
}

function Brief({
  data,
  prepare,
  busy,
}: {
  data: Answer;
  prepare: () => void;
  busy: boolean;
}) {
  const [selected, setSelected] = useState<Selection>();
  const code = (f: Finding) => data.sources.findIndex((s) => s.id === f.source);
  const metrics = data.findings.filter((f) =>
    /^(Current|Team on|Issue status)/.test(f.label),
  );
  const notes = data.findings.filter((f) => !metrics.includes(f));
  const cite = (f: Finding) => (
    <button
      className="cite"
      aria-label={"Inspect citation " + (code(f) + 1)}
      title={f.quote}
      onClick={() => setSelected({ source: data.sources[code(f)], span: f })}
    >
      {code(f) + 1}
    </button>
  );
  const model = data.trace.model;
  const planning = data.trace.planning;
  return (
    <div className="brief">
      <div className="answer-main">
        {data.trace.openai_attempts !== undefined && (
          <p className="gpt-result" role="status">
            {data.trace.chatgpt_plan && data.trace.openai_attempts > 0
              ? "ChatGPT plan · "
              : ""}
            {data.trace.openai_attempts === 0
              ? "Handled locally. No GPT request was needed."
              : planning?.mode === "fallback"
                ? "GPT planning failed. Used local rules."
                : model?.error
                  ? "GPT planned the checks. Passage selection failed, so local extracts are shown."
                  : model
                    ? "GPT planned the checks and reviewed excerpts."
                    : "GPT planned the checks from your question."}
            {data.trace.chatgpt_error && (
              <>
                {" "}
                {data.trace.chatgpt_error === "limit"
                  ? "Usage limit reached. Try again later."
                  : data.trace.chatgpt_error === "reconnect"
                    ? "Disconnect and sign in again."
                    : "Plan usage unavailable."}{" "}
                <Usage />
              </>
            )}
          </p>
        )}
        {data.analysis && <Snapshot data={data.analysis} />}
        {data.uncertainty.length > 0 && (
          <div className="caution">{data.uncertainty.join(" ")}</div>
        )}
        {metrics.length > 0 && (
          <div className="metrics">
            {metrics.map((f, i) => (
              <div key={i}>
                <small>{f.label}</small>
                <strong>{f.text}</strong> {cite(f)}
              </div>
            ))}
          </div>
        )}
        {(data.trace.retrieval === "read-only plan" || data.analysis) &&
        notes.length > 0 ? (
          <div className="findings plan-groups">
            {data.sources.map((s) => {
              const claims = notes.filter((f) => f.source === s.id);
              if (!claims.length) return null;
              return (
                <section key={s.id}>
                  <div className="row">
                    <Source provider={s.provider} />
                    <strong>
                      {s.provider === "github"
                        ? "#" + s.external_id.split("/").pop() + " · "
                        : ""}
                      {s.title}
                    </strong>
                  </div>
                  <dl>
                    {claims.map((f, i) => (
                      <div key={i}>
                        <dt>
                          {f.label
                            .replace(/^#\d+ · /, "")
                            .replace(/^#\d+ depends on/, "Depends on")}
                        </dt>
                        <dd>
                          {f.text} {cite(f)}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </section>
              );
            })}
          </div>
        ) : (
          notes.length > 0 && (
            <div className="findings">
              <h3>
                {notes[0].label === "Selected passage"
                  ? "Selected passages"
                  : "Evidence timeline"}
              </h3>
              {notes.map((f, i) => (
                <div className="finding" key={i}>
                  <small>
                    {f.label === "Engineering note"
                      ? "Issue"
                      : f.label === "Selected passage"
                        ? "Source"
                        : f.label}
                  </small>
                  <div>
                    {f.text} {cite(f)}
                  </div>
                </div>
              ))}
            </div>
          )
        )}
      </div>
      <div className="answer-side">
        {data.recommendation && (
          <div className="next">
            <h3>Recommended action</h3>
            <p>{data.recommendation}</p>
            {data.can_draft && (
              <button className="primary" onClick={prepare} disabled={busy}>
                Prepare escalation <Icon name="right" size={15} />
              </button>
            )}
          </div>
        )}
        <div className="sources">
          <h3>
            Supporting evidence <b>{data.sources.length}</b>
          </h3>
          {data.sources.map((s, i) => (
            <button
              key={s.id}
              className="source-row"
              onClick={() => setSelected({ source: s })}
            >
              <span className="cite">{i + 1}</span>
              <div>
                {s.title}
                <small>
                  {s.location} · v{s.revision}
                </small>
              </div>
              <Source provider={s.provider} />
            </button>
          ))}
        </div>
        <details className="trace">
          <summary>
            Investigation trace · {Math.round(data.trace.total_ms)} ms
          </summary>
          <p>
            {data.trace.embedding
              ? "Full text + " + data.trace.embedding + " + graph"
              : data.trace.retrieval === "read-only plan"
                ? "Planned issue and decision checks"
                : data.analysis
                  ? "Project records and policy checks"
                  : "Direct issue lookup"}{" "}
            · {data.trace.retrieval_ms} ms
          </p>
          <ol>
            {data.trace.steps.map((step, i) => (
              <li key={i}>{step}</li>
            ))}
          </ol>
          {(planning?.mode === "local" || planning?.mode === "openai") && (
            <p>
              Plan · {planning.name} · {planning.ms} ms ·{" "}
              {planning.input_tokens} input tokens · {planning.output_tokens}{" "}
              output tokens
            </p>
          )}
          {model?.error ? (
            <p>Passage selection unavailable. Showing source extracts.</p>
          ) : (
            model && (
              <p>
                {model.name} · {model.input_tokens} input tokens ·{" "}
                {model.output_tokens} output tokens
              </p>
            )
          )}
          {data.trace.openai_attempts ? (
            <p>
              {data.trace.chatgpt_plan ? "ChatGPT plan" : "OpenAI API"} ·{" "}
              {data.trace.openai_attempts} attempted ·{" "}
              {data.trace.chatgpt_plan ? (
                <Usage />
              ) : (
                "Check API billing for cost"
              )}
            </p>
          ) : (
            <p>Local inference · $0 provider fees</p>
          )}
        </details>
      </div>
      {selected && (
        <SourcePanel
          selection={selected}
          close={() => setSelected(undefined)}
        />
      )}
    </div>
  );
}

function suggestions(items: Evidence[]) {
  const questions = new Set<string>();
  for (const item of items) {
    const project = item.assertions.find(
      (f) => f.predicate === "part of",
    )?.object;
    if (!project) continue;
    if (
      item.provider === "github" &&
      item.assertions.some((f) => f.predicate === "depends on")
    )
      questions.add("What is blocking " + project + "?");
    if (item.assertions.some((f) => f.predicate === "decided"))
      questions.add("What was decided for " + project + "?");
  }
  const issue = items.find((i) => i.provider === "github");
  if (issue)
    questions.add("Who owns #" + issue.external_id.split("/").pop() + "?");
  return Array.from(questions).slice(0, 3);
}

export function Investigation({ items, onDraft }: Props) {
  const sample = items.some(
    (x) =>
      x.id === "acme-report" &&
      x.external_id === "C201/341" &&
      x.location === "#customer-support",
  )
    ? "Acme’s Salesforce sync failed again. What happened last time and who owns the issue?"
    : items.some((x) => x.id === "atlas-ledger")
      ? "Why did Atlas revenue change?"
      : items.some((x) => x.id === "atlas-721")
        ? "Who is affected by the Atlas renewal policy?"
        : "";
  const [question, setQuestion] = useState(sample);
  const [options, setOptions] = useState(() =>
    new URLSearchParams(location.search).has("chatgpt"),
  );
  const [gptReady, setGptReady] = useState(false);
  const [shareExcerpts, setShareExcerpts] = useState<"plan" | "api" | null>(
    null,
  );
  useEffect(() => {
    request<{ openai: boolean }>("ai")
      .then((r) => setGptReady(r.openai))
      .catch(() => setGptReady(false));
  }, []);
  const [local, setLocal] = useState(false);
  const [plan, setPlan] = useState(false);
  const [answer, setAnswer] = useState<Answer>();
  const [topic, setTopic] = useState<Evidence>();
  const [previous, setPrevious] = useState<string>();
  const [asked, setAsked] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const draftKey = useRef(crypto.randomUUID());
  async function run(
    prompt = question,
    gpt?: "plan" | "plan_and_select",
    chatgpt_model?: string,
  ) {
    if (busy || prompt.trim().length < 3) return;
    setShareExcerpts(null);
    setQuestion(prompt);
    setBusy(true);
    setError("");
    setAnswer(undefined);
    setAsked(prompt);
    setPrevious(topic?.id);
    try {
      const result = await request<Answer>("investigate", {
        question: prompt,
        local_model: !gpt && local,
        plan_with_model: !gpt && plan,
        gpt,
        chatgpt_model,
        context: topic ? { id: topic.id, revision: topic.revision } : undefined,
      });
      setAnswer(result);
      setTopic(undefined);
      draftKey.current = crypto.randomUUID();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  // Activity restores this view on tab changes. Only start the sample once per evidence set.
  const started = useRef(false);
  useEffect(() => {
    if (!started.current && sample) void run();
    started.current = true;
  }, []);
  async function prepare() {
    if (!answer) return;
    const evidence = Object.fromEntries(
      answer.sources
        .filter((s) => ["platform-1842", "acme-report"].includes(s.id))
        .map((s) => [s.id, s.revision]),
    );
    setBusy(true);
    try {
      const { id } = await request<{ id: string }>("workflows", {
        id: draftKey.current,
        evidence,
      });
      onDraft(id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="page">
      <div className="row investigation-heading">
        <h1>Investigate</h1>
        <button
          aria-expanded={options}
          aria-controls="model-options"
          onClick={() => {
            setOptions(!options);
            setShareExcerpts(null);
          }}
        >
          <Icon name="network" size={16} /> AI options
          {plan || local ? " · Local" : ""}
          <Icon name="right" size={14} />
        </button>
      </div>
      <form
        className="ask"
        onSubmit={(e) => {
          e.preventDefault();
          void run();
        }}
      >
        <div className="row">
          <Icon name="search" size={20} />
          <textarea
            rows={2}
            onFocus={(e) => {
              if (question === asked) e.target.select();
            }}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                void run();
              }
            }}
            aria-label="Investigation question"
            maxLength={600}
            required
            minLength={3}
            placeholder="Ask about an issue or customer…"
            value={question}
            onChange={(e) => {
              setShareExcerpts(null);
              setQuestion(e.target.value);
            }}
          />
          <button
            className="primary"
            disabled={busy || question.trim().length < 3}
          >
            Investigate
          </button>
        </div>
        <div id="model-options" className="model-options" hidden={!options}>
          <label>
            <input
              type="checkbox"
              checked={plan}
              onChange={(e) => setPlan(e.target.checked)}
            />
            Plan with local Ollama
          </label>
          <label>
            <input
              type="checkbox"
              checked={local}
              onChange={(e) => setLocal(e.target.checked)}
            />{" "}
            Select passages with local Ollama
          </label>
          <ChatGPT
            disabled={busy || question.trim().length < 3}
            share={shareExcerpts === "plan"}
            setShare={(allow) => setShareExcerpts(allow ? "plan" : null)}
            run={(model) =>
              void run(
                question,
                shareExcerpts === "plan" ? "plan_and_select" : "plan",
                model,
              )
            }
          />
          {gptReady && (
            <div className="gpt-options">
              <strong>GPT via separately billed API</strong>
              <p>
                Run once with GPT sends your question to OpenAI for planning.
                API charges may apply. The regular Investigate button stays
                local.
              </p>
              <label>
                <input
                  type="checkbox"
                  checked={shareExcerpts === "api"}
                  onChange={(e) =>
                    setShareExcerpts(e.target.checked ? "api" : null)
                  }
                />
                Also let GPT select from up to 12 source excerpts
              </label>
              <button
                type="button"
                className="primary"
                disabled={busy || question.trim().length < 3}
                onClick={() =>
                  void run(
                    question,
                    shareExcerpts === "api" ? "plan_and_select" : "plan",
                  )
                }
              >
                Run once with GPT
              </button>
            </div>
          )}
        </div>
      </form>
      <Questions
        question={asked}
        topic={previous}
        sources={answer && asked === question ? answer.sources : []}
        busy={busy}
        restore={(q) => {
          setTopic(items.find((x) => x.id === q.topic));
          setShareExcerpts(null);
          setQuestion(q.question);
          setAnswer(undefined);
          document.querySelector("textarea")?.focus();
        }}
      >
        {answer && answer.sources.some((s) => s.provider === "github") && (
          <div className="row follow">
            {answer.sources
              .filter((s) => s.provider === "github")
              .map((s) => (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => {
                    setTopic(s);
                    setQuestion("");
                    setAnswer(undefined);
                    document.querySelector("textarea")?.focus();
                  }}
                >
                  Follow up on #{s.external_id.split("/").pop()}
                </button>
              ))}
          </div>
        )}
      </Questions>
      {topic && (
        <div className="row follow">
          Following up on {topic.title}
          <button type="button" onClick={() => setTopic(undefined)}>
            Clear
          </button>
        </div>
      )}
      {error && <div role="alert">{error}</div>}
      {busy && !answer && <p role="status">Reviewing accessible sources…</p>}
      {answer && (
        <>
          {asked !== question && <p>Results for “{asked}”</p>}
          <Brief
            data={answer}
            prepare={prepare}
            busy={busy || asked !== question}
          />
        </>
      )}
      {!answer && !busy && !error && (
        <div className="suggestions">
          {topic ? (
            <p>Ask about ownership, status or dependencies for this issue.</p>
          ) : items.length === 0 ? (
            <p>No evidence is available. Check your sources in Integrations.</p>
          ) : (
            <>
              <h3>Ask about your evidence</h3>
              {suggestions(items).map((q) => (
                <button key={q} onClick={() => void run(q)}>
                  <Icon name="search" size={16} />
                  {q}
                  <Icon name="right" size={15} />
                </button>
              ))}
              <p>
                Include a project, customer or issue number to narrow your
                search.
              </p>
            </>
          )}
        </div>
      )}
    </div>
  );
}
