# Architecture and trust boundaries

## What runs today

```mermaid
flowchart LR
    Identities[Synthetic identities] --> Bootstrap[Admin bootstrap]
    Files[Eight synthetic source formats] --> Adapters[Source adapters]
    Adapters --> Import[Ingestion role]
    Import --> DB
    Migration[Alembic] --> Bootstrap
    Bootstrap --> DB[(PostgreSQL 16)]
    Browser[Local React client] --> API[FastAPI]
    Browser --> Sessions[Member key and browser session]
    Sessions --> API
    Sessions --> DB
    Lab[Optional private sandbox] --> Adapters
    API -->|Question only| Planner[Optional Ollama planning]
    Planner -->|Two flags| API
    API -->|Opt-in question| GPT[External OpenAI Responses API]
    GPT -->|Two flags| API
    Retrieval -->|Separately approved excerpts| GPT
    GPT -->|Passage indices| Findings
    API --> Reader[Restricted SQL role]
    Reader --> Policy[Transaction-local organization and viewer]
    Policy --> DB
    DB -->|Visible revisions| Retrieval[Full text + pgvector + graph]
    Retrieval --> Findings[Verified spans and uncertainty]
    Retrieval --> Local[Optional Ollama selector]
    Local --> Findings
    Findings --> API
    API --> Review[Workflow coordinator]
    Review --> DB
    DB --> Worker[Leased worker]
    Worker --> Sandbox[Synthetic tracker]
    Sandbox -->|Receipt| DB
```

The admin process prepares one dedicated synthetic cluster. It creates authentication, reader, ingestion, coordinator and worker logins, migrates the schema and inserts synthetic identities. The [ingestion process](ingestion.md) then applies each page under the ingestion role. Run one bootstrap at a time. The API uses a restricted reader for evidence and a personal coordinator for workflows. It refuses a superuser or BYPASSRLS reader at startup. The worker alone can insert sandbox comments. Every query establishes both organization and viewer inside a transaction. The policy on memberships exposes the current membership. Resource policies require an explicit matching grant and a live resource. Version visibility requires both a visible resource and a ready source. The API returns only its latest revision.

| Table | Key and purpose |
| --- | --- |
| organizations | Stable tenant ID |
| memberships | Organization, local member ID and role. The escalation policy checks roles and grants. |
| access_keys / browser_sessions | Member key digest and expiring browser session hashes. Key replacement deletes linked sessions. |
| excluded_sources | A member can opt out of a provider. The version visibility policy enforces this preference. |
| meeting_plans | Per-member agenda order, evidence revisions, save time and optimistic version. |
| resources | Organization and local ID, plus unique provider and external ID within the tenant. Includes source URI, location, curated case and deletion time. |
| resource_versions | Organization, resource and revision. Immutable by API design. Original occurrence, source edit and ingestion times are separate. |
| access_grants | Organization, local user and resource. Composite foreign keys require both endpoints in the same tenant. |
| sync_state | A locked cursor, prefix digest, health and attempt times per organization and provider. |
| sync_events | Receipt per source event ID with normalized fingerprint, change time and result. |
| runs | Workflow UUID, requester, revision, approved digest, evidence, state, attempts and lease |
| run_events | State transitions, revision digests, actors and timestamps |
| catalog_terms | Lexemes per immutable revision. Reader access depends on visibility of the underlying version. |
| review_events | Member-scoped signoff, reading, mute and acknowledgement history indexed by content fingerprint. |
| saved_questions | Private prompt, selected context, revision map and answer rating. Entries expire after 30 days. |
| worker_heartbeat | One timestamp shared by workers. No organization or task details. |
| sandbox_comments | One synthetic receipt per operation, with a unique run ID |

Recorded evidence uses fixture URIs. The sandbox reader constructs GitHub issue URLs from its pinned repository. Investigations cite exact revision and field offsets. The database reader can see older versions of currently granted resources. The API exposes only the current version.

## Accounts and sessions

Bootstrap maps randomly generated, 32-byte member keys to existing synthetic memberships. The native launcher creates private files under `.local/`. Docker uses a separate ignored `.env` file. A key functions as a reusable bearer credential. Anyone able to read it can sign in as that synthetic member. Never replace it with a human password. Only the bootstrap role can issue or rotate a key.

The authentication role exchanges a key for an eight-hour server-side session. PostgreSQL stores hashes of both values. An HttpOnly cookie carries the session token on /api paths. SameSite is strict and the Secure flag follows the request scheme. Native HTTP is restricted to loopback. After login the browser gets a session binding from /api/me. Subsequent requests supply that binding so a stale tab cannot accidentally operate under another account. Writes require a custom header and reject a mismatching Origin. Each process accepts up to 30 login attempts in a rolling minute across all users.

Sign-out revokes the current token, and rotation revokes every token for that key. Browser tabs notify each other of changes. Investigations recheck session binding and source revisions after planning and model selection. Already delivered content cannot be recalled. Rotate keys on the native installation using the command in the [README](../README.md). In Docker a changed environment variable alone does not rotate a key in a persistent database. Explicitly set SYNAPSE_ROTATE to the matching suffix, such as NORTHSTAR_MAYA, for one bootstrap run with the new generated value. Remove that setting afterwards.

This model is for a trusted development machine. A hosted installation still needs a production identity provider, transport security, managed secrets and an independent access review. See [session management guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).

## Threat model

| Risk | Current control and test | Remaining limitation |
| --- | --- | --- |
| Client changes tenant or identity | Session lookup, binding and member-scoped database policies. Tests cover forged parameters and cross-tenant session switches. | Trusted local key storage. No enterprise SSO or MFA. |
| Same IDs across tenants | Composite keys and row-level security. Test Meridian and Northstar using identical IDs. | The SQL role trusts the server to set context. Direct SQL access or a compromised application bypasses that trust. |
| Hidden record enumeration | Missing and forbidden detail responses match. Browser checks reuse a record ID under another viewer. | Timing differences are untested. |
| Pool reuse | Transaction-local settings and a follow-up query without context. | Background tasks must establish their own context later. |
| Deleted or revoked evidence | Policies filter on every read. Tests exercise revocation across bootstrap. | Already delivered data cannot be recalled. Visible tabs refresh every 30 seconds and on return. No hard purge. |
| Privileged operations | Separate admin, ingestion and read-only roles. Tests cover direct write denial and hidden receipts. | The local machine and its database administrator are trusted. |
| Malicious source content | React renders plain text. Model output is restricted to two routing flags and passage indices. Independent approval rules control the only action. | Misleading claims can still influence a reviewer. No general sensitive-data classifier. |

## Decision records

| Decision | Rationale | Evidence that would change it |
| --- | --- | --- |
| 001 · Modular Python app plus a worker when needed | A shared transactional database keeps ingestion and API data consistent. Independent services would create synchronization work. | Measured load or independent deployment boundaries. |
| 002 · PostgreSQL first | Relational permissions, identifiers, versions and bounded joins share a transaction. Neo4j would introduce another copy of permission-sensitive data. | Profile one to three hops at realistic fan-out before choosing a dedicated graph store. |
| 003 · Stable resources with versioned evidence | Preserve source time and ingestion time. Later assertions need separate validity intervals. | Add full bitemporal reconstruction only for questions about what was known at a prior instant. |
| 004 · Authorize before retrieval | Filtering generated text is too late. Apply access rules to every candidate, alias, derived claim and relationship. | Test revocation before introducing graph expansion or caches. |
| 005 · Measure hybrid and graph retrieval incrementally | Identifier lookup and text similarity solve different questions. Extra retrieval stages consume latency and evidence budget. | Retain graph expansion only when held-out tasks benefit. |
| 006 · Typed investigation plans | A fixed escalation has a bounded sequence. LangGraph introduces state management before substantial branching exists. | Reconsider for multiple dynamic plans, interruptions and replanning. |
| 007 · Small durable worker first | PostgreSQL can hold leases, checkpoints and retries for one workflow. Temporal adds a runtime and durable history. | Reconsider before implementing general timers, nested workflows or compensations. |
| 008 · Approval binds an immutable revision | A user must inspect the exact destination and payload. Any material change requires new approval. | Test edits, stale evidence, revoked privileges and concurrent dispatch. |
| 009 · Separate ingestion and actions | Direct adapters preserve cursors and provider-specific access semantics. MCP may later standardize tool discovery. | Add MCP for a concrete consumer while retaining independent authorization. |
| 010 · Synthetic fixtures only | Reproducible cases and failure injection keep customer data out of development. | Real integrations need a separately authorized sandbox, scoped secrets and a deletion policy. |

The [retrieval benchmark](evaluation.md) tests the rationale for 005. The [execution guide](execution.md) describes the implemented scope of 006–009. The GitHub reader has synthetic HTTP contract tests. The [device grant](ingestion.md#github-app-device-sign-in) uses simulated responses in tests. The [CLI fixture](ingestion.md#native-github-cli-lab) was tested against live GitHub. Live device authorization and MCP remain future work. See [investigation and operations](operations.md) for planning boundaries and performance measurements.
