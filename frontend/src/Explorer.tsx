import { useState } from "react";
import type { Evidence, Fact } from "./client";
import { Icon, Source } from "./icons";
import "./explorer.css";

const categories: Record<string, string> = {
  "mentions customer": "Customer",
  "mentions service": "Service",
  "owned by": "Team",
  "authored by": "Person",
  "assigned to": "Person",
  "part of": "Project",
  "depends on": "Issue",
  references: "Issue",
  tracks: "Issue",
};
const groups = ["Customer", "Project", "Issue", "Team", "Service", "Person"];
type Entity = {
  key: string;
  name: string;
  group: string;
  aliases: Set<string>;
  docs: Set<string>;
};

function entity(f: Fact) {
  const group = categories[f.predicate];
  return group ? group + "-" + (f.canonical || f.object).toLowerCase() : "";
}

function directory(items: Evidence[]) {
  const nodes = new Map<string, Entity>();
  for (const doc of items) {
    for (const f of doc.assertions) {
      const key = entity(f);
      if (!key) continue;
      const group = categories[f.predicate];
      const node = nodes.get(key) ?? {
        key,
        group,
        name:
          f.object === "salesforce" ? "Salesforce" : f.canonical || f.object,
        aliases: new Set<string>(),
        docs: new Set<string>(),
      };
      if (f.object !== node.name) node.aliases.add(f.object);
      node.docs.add(doc.id);
      nodes.set(key, node);
    }
  }
  return Array.from(nodes.values()).sort(
    (a, b) =>
      groups.indexOf(a.group) - groups.indexOf(b.group) ||
      b.docs.size - a.docs.size ||
      a.name.localeCompare(b.name),
  );
}

function displayDate(iso: string) {
  return new Date(iso).toLocaleDateString("en-US", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

function trace(doc: Evidence, f: Fact) {
  const value = Array.from(doc[f.field]);
  return value.slice(f.start, f.end).join("");
}

export function Explorer({
  items,
  open,
  unavailable,
}: {
  items: Evidence[];
  open: (id: string) => void;
  unavailable: string[];
}) {
  const [query, setQuery] = useState("");
  const [current, select] = useState("");
  const [past, showPast] = useState(true);
  const nodes = directory(items);
  const visible = nodes.filter((n) =>
    (n.group + " " + n.name + " " + [...n.aliases].join(" "))
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  const focus = visible.find((n) => n.key === current) ?? visible[0];
  const records = items.filter(
    (i) =>
      focus?.docs.has(i.id) &&
      i.assertions.some(
        (f) => entity(f) === focus.key && (past || !f.valid_to),
      ),
  );
  const related = nodes.filter(
    (n) =>
      n !== focus &&
      records.some(
        (i) =>
          n.docs.has(i.id) &&
          i.assertions.some(
            (f) => entity(f) === n.key && (past || !f.valid_to),
          ),
      ),
  );
  function follow(key: string) {
    setQuery("");
    select(key);
    document.querySelector(".explorer")?.scrollTo(0, 0);
  }
  return (
    <div className="page explorer">
      <h1>Knowledge explorer</h1>
      {unavailable.length > 0 && (
        <p role="status">
          Evidence from {unavailable.join(" and ")} is temporarily unavailable.
        </p>
      )}
      <div className="explore-layout">
        <div className="directory">
          <label className="row">
            <Icon name="search" size={16} />
            <input
              type="search"
              aria-label="Find an entity"
              placeholder="Find an entity…"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                select("");
              }}
            />
          </label>
          <div className="entity-list">
            {groups.map(
              (group) =>
                visible.some((n) => n.group === group) && (
                  <div key={group}>
                    <h4>{group === "Person" ? "People" : group + "s"}</h4>
                    {visible
                      .filter((n) => n.group === group)
                      .map((n) => (
                        <button
                          key={n.key}
                          aria-pressed={n === focus}
                          onClick={() => select(n.key)}
                        >
                          {n.name}
                          <b>{n.docs.size}</b>
                        </button>
                      ))}
                  </div>
                ),
            )}
          </div>
        </div>
        {focus ? (
          <div className="connections">
            <div className="node-heading row">
              <div className="node-icon">
                <Icon name="network" size={24} />
              </div>
              <div>
                <small>{focus.group}</small>
                <h2>{focus.name}</h2>
                {focus.aliases.size > 0 && (
                  <small>
                    Also recorded as {[...focus.aliases].join(", ")}
                  </small>
                )}
              </div>
              <label className="row">
                <input
                  type="checkbox"
                  checked={past}
                  onChange={(e) => showPast(e.target.checked)}
                />
                Include past ownership
              </label>
            </div>
            {focus.group === "Issue" &&
              !records.some((doc) =>
                doc.assertions.some(
                  (f) => f.predicate === "tracks" && entity(f) === focus.key,
                ),
              ) && (
                <p role="status">
                  Reference only. The issue itself is unavailable in this
                  workspace.
                </p>
              )}
            <h3>Connected through shared evidence</h3>
            <div className="neighbors">
              {related.map((n) => (
                <button key={n.key} onClick={() => follow(n.key)}>
                  <small>{n.group}</small>
                  {n.name}
                  <Icon name="right" size={13} />
                </button>
              ))}
              {!related.length && <p>No other entities in these records.</p>}
            </div>
            <h3>Supporting records · {records.length}</h3>
            {records.map((doc) => (
              <div className="proof" key={doc.id}>
                <div className="row">
                  <Source provider={doc.provider} />
                  {doc.location} · Revision {doc.revision}
                  <time>{displayDate(doc.source_updated_at)}</time>
                </div>
                <button onClick={() => open(doc.id)}>
                  {doc.title}
                  <Icon name="right" size={15} />
                </button>
                {doc.assertions.map((f, i) => {
                  if (
                    !(
                      entity(f) === focus.key ||
                      ["owned by", "decided", "depends on"].includes(
                        f.predicate,
                      )
                    ) ||
                    (!past && f.valid_to)
                  )
                    return null;
                  return (
                    <div className="assertion" key={i}>
                      <div>
                        {f.predicate} <strong>{f.object}</strong>
                        {f.valid_to && " until " + displayDate(f.valid_to)}
                        {f.valid_from && " from " + displayDate(f.valid_from)}
                        <small>{f.kind}</small>
                      </div>
                      <blockquote>{trace(doc, f)}</blockquote>
                    </div>
                  );
                })}
              </div>
            ))}
            {!records.length && (
              <p>
                Only past ownership records match. Include past ownership to
                inspect them.
              </p>
            )}
          </div>
        ) : (
          <p>
            {items.length
              ? "No matching entities."
              : "No evidence is currently available."}
          </p>
        )}
      </div>
    </div>
  );
}
