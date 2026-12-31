import { Activity, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Icon, Logo, Source } from "./icons";
import "./style.css";
import "./workspace.css";
import { Overview, useOverview } from "./Overview";
import { Investigation } from "./Investigation";
import { Integrations, type Health, labels, sources } from "./Integrations";
import { Meetings } from "./Meetings";
import { Explorer } from "./Explorer";
import { Workflows } from "./Workflows";
import { SignIn, SignOut } from "./Session";
import { request, bindSession, type Evidence as RecordItem } from "./client";

type Profile = {
  session: string | null;
  organization: string;
  display_name: string;
  role: string;
};
type Workspace = { profile: Profile; items: RecordItem[]; health: Health[] };
const initials = (name: string) =>
  name
    .split(" ")
    .map((x) => x[0])
    .join("");
const date = (item: RecordItem, long = false) =>
  new Date(item.occurred_at).toLocaleString("en-US", {
    month: long ? "long" : "short",
    day: "numeric",
    timeZone: "UTC",
    ...(long
      ? {
          year: "numeric",
          hour: "numeric",
          minute: "2-digit",
          timeZoneName: "short",
        }
      : {}),
  });
const origin = (item: RecordItem) =>
  item.location +
  (item.provider === "github" ? " #" + item.external_id.split("/").pop() : "");
const matches = (item: RecordItem, query: string) =>
  [item.title, item.body, item.author, origin(item), item.case_name]
    .join(" ")
    .toLowerCase()
    .includes(query.toLowerCase().trim());

function Reader({
  item,
  related,
  open,
  back,
}: {
  item: RecordItem;
  related: RecordItem[];
  open: (id: string) => void;
  back: () => void;
}) {
  const [copy, setCopy] = useState("Copy link");
  async function copyLink() {
    try {
      const url = new URL(location.href);
      url.hash = item.id;
      await navigator.clipboard.writeText(url.href);
      setCopy("Copied");
      setTimeout(() => setCopy("Copy link"), 2000);
    } catch {
      setCopy("Copy failed");
    }
  }
  return (
    <article>
      <div className="row toolbar">
        <button className="mobile" onClick={back}>
          <Icon name="back" />
          Back
        </button>
        <span className="origin">
          <Source provider={item.provider} />
          {origin(item)}
        </span>
        <button className="copy" onClick={copyLink}>
          <Icon name={copy === "Copied" ? "check" : "link"} size={15} />
          {copy}
        </button>
      </div>
      <h2>{item.title}</h2>
      <div className="byline row">
        <span className="avatar">{initials(item.author)}</span>
        <div>
          <strong>{item.author}</strong>
          <small>{date(item, true)}</small>
        </div>
      </div>
      <div className="body">{item.body}</div>
      {related.length > 0 && (
        <section>
          <h3>From the same case</h3>
          {related.map((row) => (
            <button
              className="related"
              key={row.id}
              onClick={() => open(row.id)}
            >
              <Source provider={row.provider} />
              <span>{row.title}</span>
              <Icon name="right" size={14} />
            </button>
          ))}
        </section>
      )}
      <div className="footnote">
        <Icon name="lock" size={14} />
        Revision {item.revision}
        {item.revision > 1 &&
          " · Edited " +
            date({ ...item, occurred_at: item.source_updated_at }, true)}
      </div>
    </article>
  );
}

function Library({ profile, items, health }: Workspace) {
  const overview = useOverview(
    items.map((i) => i.id + ":" + i.revision).join("/"),
  );
  const alertCount =
    overview.data?.alerts.filter((a) => !a.control.enabled).length ?? 0;
  const [caseName, setCase] = useState("");
  const [source, setSource] = useState("");
  const [query, setQuery] = useState("");
  const [ascending, setAscending] = useState(false);
  const [menu, setMenu] = useState(false);
  const hash = location.hash.slice(1);
  const [tab, setTab] = useState(
    !hash || hash === "investigate"
      ? "Investigate"
      : hash === "overview"
        ? "Overview"
        : hash === "integrations"
          ? "Integrations"
          : hash === "meetings"
            ? "Meetings"
            : hash === "knowledge"
              ? "Knowledge"
              : hash === "workflows"
                ? "Workflows"
                : "Evidence",
  );
  const [job, setJob] = useState("");
  const [selected, setSelected] = useState(
    hash === "library" || tab !== "Evidence" ? "" : hash,
  );
  function navigate(next: string) {
    setTab(next);
    setMenu(false);
    setJob("");
    history.replaceState(null, "", "#" + next.toLowerCase());
  }
  const search = useRef<HTMLInputElement>(null);
  const unavailable = health
    .filter((h) => h.included && h.status !== "ready")
    .map((h) => sources[h.provider]);
  const cases = [...new Set(items.map((x) => x.case_name))];
  const scoped = items.filter(
    (x) =>
      (!caseName || x.case_name === caseName) &&
      (!source || x.provider === source),
  );
  const results = scoped.filter((x) => matches(x, query));
  if (ascending) results.reverse();
  const active = selected ? results.find((x) => x.id === selected) : results[0];
  const related = items.filter(
    (x) => x.case_name === active?.case_name && x.id !== active.id,
  );
  function open(id: string) {
    history.replaceState(null, "", id ? "#" + id : "#library");
    setTab("Evidence");
    setSelected(id);
    document.querySelector("article")?.scrollTo(0, 0);
  }
  function scope(name = "", provider = "") {
    setCase(name);
    setSource(provider);
    setQuery("");
    setMenu(false);
    open("");
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.key === "Escape") setMenu(false);
      if (
        tab === "Evidence" &&
        e.key === "/" &&
        document.activeElement !== search.current
      ) {
        e.preventDefault();
        search.current?.focus();
      }
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [tab]);

  return (
    <div className={"app" + (menu ? " expanded" : "")}>
      {menu && (
        <button
          aria-label="Close navigation"
          className="shade"
          onClick={() => setMenu(false)}
        />
      )}
      <aside>
        <div className="brand row">
          <Logo />
          Synapse
        </div>
        <nav aria-label="Evidence filters">
          <button
            aria-pressed={tab === "Overview"}
            onClick={() => navigate("Overview")}
          >
            <Icon name="pulse" />
            Overview
            {alertCount > 0 && <b className="alert-count">{alertCount}</b>}
          </button>
          <button
            aria-pressed={tab === "Investigate"}
            onClick={() => navigate("Investigate")}
          >
            <Icon name="search" />
            Investigate
          </button>
          <button
            aria-pressed={tab === "Knowledge"}
            onClick={() => navigate("Knowledge")}
          >
            <Icon name="network" />
            Knowledge
          </button>
          <button
            aria-pressed={tab === "Meetings"}
            onClick={() => navigate("Meetings")}
          >
            <Icon name="calendar" />
            Meeting prep
          </button>
          <button
            aria-pressed={tab === "Workflows"}
            onClick={() => navigate("Workflows")}
          >
            <Icon name="workflows" />
            Workflows
          </button>
          <button
            aria-pressed={tab === "Evidence" && !source && !caseName}
            onClick={() => scope()}
          >
            <Icon name="library" />
            All evidence <b>{items.length}</b>
          </button>
          <h4>Cases</h4>
          {cases.map((name) => (
            <button
              key={name}
              aria-pressed={tab === "Evidence" && name === caseName}
              onClick={() => scope(name)}
            >
              <Icon name="folder" />
              {name}
            </button>
          ))}
          <h4>Sources</h4>
          <button
            aria-pressed={tab === "Integrations"}
            onClick={() => navigate("Integrations")}
          >
            <Icon name="link" />
            Integrations
          </button>
          {health
            .filter((h) => h.included)
            .map(({ provider: id, status, last_success_at }) => (
              <button
                key={id}
                aria-pressed={tab === "Evidence" && source === id}
                onClick={() => scope("", id)}
              >
                <Source provider={id} />
                <span>
                  {sources[id]}
                  <small
                    className={"health " + status}
                    title={
                      last_success_at
                        ? "Last successful page · " +
                          new Date(last_success_at).toLocaleString()
                        : undefined
                    }
                  >
                    {labels[status]}
                    {last_success_at &&
                      " · " +
                        new Date(last_success_at).toLocaleTimeString([], {
                          hour: "numeric",
                          minute: "2-digit",
                        })}
                  </small>
                </span>
                <b>{items.filter((i) => i.provider === id).length}</b>
              </button>
            ))}
          <button className="refresh" onClick={() => location.reload()}>
            <Icon name="refresh" size={15} />
            Refresh evidence
          </button>
        </nav>
        <div className="user row">
          <span className="avatar">{initials(profile.display_name)}</span>
          <div>
            <strong>{profile.display_name}</strong>
            <small>{profile.role}</small>
            {profile.session && <SignOut />}
          </div>
        </div>
      </aside>
      <main className={tab === "Evidence" && selected ? "detail" : ""}>
        <header className="row">
          <button
            className="mobile"
            aria-label="Open navigation"
            onClick={() => setMenu(true)}
          >
            <Icon name="menu" />
          </button>
          <Icon name="building" />
          {profile.organization}
          <Icon name="right" size={14} />
          <strong>{tab}</strong>
          <span className="tag">Synthetic data</span>
        </header>
        <Activity mode={tab === "Investigate" ? "visible" : "hidden"}>
          <Investigation
            key={items.map((i) => i.id + ":" + i.revision).join("/")}
            items={items}
            onDraft={(id) => {
              navigate("Workflows");
              setJob(id);
            }}
          />
        </Activity>
        {tab === "Investigate" ? null : tab === "Overview" ? (
          <Overview
            state={overview}
            open={(id) => {
              scope();
              open(id);
            }}
          />
        ) : tab === "Integrations" ? (
          <Integrations
            items={items}
            health={health}
            view={(provider) => scope("", provider)}
          />
        ) : tab === "Meetings" ? (
          <Meetings
            key={items.map((i) => i.id + ":" + i.revision).join("/")}
            open={(id) => {
              scope();
              open(id);
            }}
          />
        ) : tab === "Knowledge" ? (
          <Explorer
            items={items}
            unavailable={unavailable}
            open={(id) => {
              scope();
              open(id);
            }}
          />
        ) : tab === "Workflows" ? (
          <Workflows initial={job} />
        ) : (
          <div className="workspace">
            <div className="heading row">
              <h1>
                {caseName ||
                  sources[source as keyof typeof sources] ||
                  "Evidence library"}
              </h1>
              <label className="row">
                <Icon name="search" />
                <input
                  type="search"
                  aria-label="Search evidence"
                  placeholder="Search evidence…"
                  ref={search}
                  value={query}
                  onChange={(e) => {
                    setQuery(e.target.value);
                    open("");
                  }}
                />
                <kbd>/</kbd>
              </label>
            </div>
            {unavailable.length > 0 && (
              <div className="sync-notice" role="status">
                Evidence from {unavailable.join(" and ")} is hidden until
                synchronization completes.
              </div>
            )}
            <div className="panes">
              <div className="list">
                <div className="count row">
                  <strong>
                    {results.length}{" "}
                    {results.length === 1 ? "record" : "records"}
                  </strong>
                  <button onClick={() => setAscending(!ascending)}>
                    <Icon name="sort" size={15} />
                    {ascending ? "Oldest first" : "Newest first"}
                  </button>
                </div>
                <div className="items">
                  {results.map((item) => (
                    <button
                      className="entry"
                      key={item.id}
                      aria-pressed={active === item}
                      onClick={() => open(item.id)}
                    >
                      <span className="row">
                        <Source provider={item.provider} />
                        <span>{origin(item)}</span>
                        <time>{date(item)}</time>
                      </span>
                      <strong>{item.title}</strong>
                      <span className="preview">{item.body}</span>
                    </button>
                  ))}
                </div>
              </div>
              {active ? (
                <Reader
                  key={active.id}
                  item={active}
                  related={related}
                  open={(id) => {
                    setSource("");
                    setQuery("");
                    open(id);
                  }}
                  back={() => open("")}
                />
              ) : (
                <div className="empty">
                  <Icon name="search" size={24} />
                  {selected ? "Record unavailable" : "No matching evidence"}
                  <button onClick={() => scope()}>Show all evidence</button>
                </div>
              )}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

function App() {
  const [data, setData] = useState<Workspace>();
  const [locked, setLocked] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (locked) return;
    const channel = new BroadcastChannel("synapse-access");
    channel.onmessage = () => location.reload();
    const lock = () => {
      setData(undefined);
      setLocked(true);
    };
    window.addEventListener("signed-out", lock);
    let active = true,
      busy = false;
    async function reload() {
      if (busy || document.hidden) return;
      busy = true;
      try {
        const profile = await request<Profile>("me");
        bindSession(profile.session);
        const [items, health] = await Promise.all([
          request<RecordItem[]>("evidence"),
          request<Health[]>("sources"),
        ]);
        if (active) {
          setData({ profile, items, health });
          setFailed(false);
        }
      } catch {
        if (active) {
          setData(undefined);
          setFailed(true);
        }
      } finally {
        busy = false;
      }
    }
    reload();
    const timer = window.setInterval(reload, 30000);
    document.addEventListener("visibilitychange", reload);
    return () => {
      active = false;
      channel.close();
      window.removeEventListener("signed-out", lock);
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", reload);
    };
  }, [locked]);
  if (locked) return <SignIn />;
  if (failed)
    return (
      <div className="empty">
        Couldn’t load the workspace.
        <button onClick={() => location.reload()}>Try again</button>
      </div>
    );
  return data ? (
    <Library {...data} />
  ) : (
    <div className="empty">Loading evidence…</div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
