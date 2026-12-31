# Product scope and acceptance criteria

## First investigation

A Northstar support engineer asks whether Acme's April Salesforce sync failures match a previous incident and who should investigate. The investigation must distinguish an observed production failure from a reproduction in staging. The primary user needs a defensible handoff to engineering, with evidence and an explicit description of missing information.

1. Resolve Acme and Salesforce against evidence visible to the viewer.
2. Cite the March 12 incident, March 14 mitigation and March 20 ownership transfer in issue 1842.
3. Explain why the April 8 staging reproduction is relevant to the April 9 report. Leave the production cause unconfirmed.
4. Recommend comparing the session IDs of the original request and retry. Attribute the current investigation to Platform and identify Sarah Chen as assignee.
5. Only on explicit request, prepare an internal comment for northstar/platform issue 1842. Show the exact payload, supporting evidence, target audience and expected effect. Require authorization to disclose the content at that destination.
6. After review and approval, recheck identity, permission, proposal revision and material changes. Dispatch to a synthetic tracker and record the receipt. An interrupted dispatch with unknown outcome must be reconciled or flagged for review.

The local demo supports all six steps for the allowlisted Acme scenario. External sends, arbitrary SQL, broad analytics and production credentials remain out of scope for the synthetic demo.

## Delivery gates

The local, synthetic MVP covers milestones 0 through 7. See [ingestion](ingestion.md), [measured results](evaluation.md) and [workflow recovery](execution.md) for reproducible checks and boundaries.

| Milestone | Requires | Exit test |
| --- | --- | --- |
| 0 · Design | Product scope | Identify persona, ground truth, evidence, disclosure rules and failure cases. |
| 1 · Foundation | 0 | Start from empty storage. Migrate and seed two tenants. Show only granted records, reject direct access and writes, serve the viewer and document the API. |
| 2 · Ingestion | 1 | Replay separate Slack and GitHub source events. Replaying a page creates no duplicates. Resume interrupted sync. Apply edits, deletions and permission changes before advancing cursors. |
| 3 · Baselines | 2 | Compare keyword, vector and hybrid retrieval with identical permissions and token budgets. Cite immutable resource revisions and spans. |
| 4 · Knowledge | 2, 3 | Resolve aliases conservatively, preserve conflicting evidence and historical ownership. Measure bounded graph expansion against the strongest simpler baseline. |
| 5 · Investigation | 4 | Produce a structured cited investigation, abstain on missing evidence and refuse injected instructions. Trace timing, tokens, tools and cost without storing sensitive bodies. |
| 6 · Execution | 1, 5 | Persist a draft, require approval of its exact revision, support cancellation and safely recover after worker termination before and after dispatch. |
| 7 · Release | 6 | Reproduce held-out scores, failure traces and an end-to-end demonstration from a clean checkout. Document unresolved limitations. |

## Verified extensions

| Extension | Local acceptance check |
| --- | --- |
| Member sessions | Two concurrent browser contexts have distinct access on one server. Revoke, expire or replace a key and check stale cookies and tab bindings. |
| Knowledge explorer | Follow a customer to a ticket and its dated ownership change. Inspect the quoted source. A reference-only viewer sees no hidden ticket details. |
| Meeting preparation | Save and reopen a cited private agenda. Reject a stale version and withhold previous selections after a grant change. |
| GitHub reader | Import four synthetic issues from a live private GitHub repository via the CLI, verify one edit and replay. Exercise pagination, retry, access loss and expiry in contract tests. |
| Integration controls | Persist per-member exclusions. Confirm filtered retrieval, redacted workflows and stale dispatch without a sandbox comment. |
| Cross-source workflows | Compare two revenue periods, inspect differing policies, preserve aliases, exclude a source and check a second member with fewer grants. |
| Personal memory | Save, rate and clear prompts. Suppress stale or inaccessible references. Exercise worker expiry. |
| Connector Lab | Ingest one verified synthetic Drive snapshot. Test raw Drive, Slack, Gmail, Calendar, Jira and Notion responses and signed Slack event delivery locally. |
| Native launcher | Start the server and worker together, check duplicate launch handling, shut down and restart. |
| Planning and time | Check optional local model routing and fallback, resolve a named project, traverse a chain, flag cycles, compare tickets and check dated ownership and superseding decisions. |
| Private reviews | Acknowledge alerts, mute a category, approve a specific report and persist onboarding progress. Hide inaccessible evidence and reject stale updates. |
| Device authorization | Simulate pending, throttled, denied, renewed and expired grants. Exercise the reader across token changes. |
| Operations | Inspect heartbeat and queue status, restore revisions and audit events, reject stale credentials and replay an interrupted operation without a duplicate. Exercise indexed reads with 100,000 synthetic records. |

See [operations](operations.md) for the measured scope and reproduction commands.

## Remaining delivery gates

1. Validate the GitHub App device flow and token rotation against GitHub. Verify identity mapping and upstream permission reconciliation before private data.
2. Establish retention and purge policies for source data and backups. Extend recovery to a clean cluster with independent credentials and measured recovery targets. Verify hosted authentication, secret isolation and access controls independently.
3. Expand the benchmark to independently authored stories, ambiguous references and conflicting reports. Measure extraction F1 and answer coverage before increasing graph complexity.
4. Validate live Slack delivery and direct Drive polling, incremental authorization, token renewal and provider-specific throttling. Keep any changes to model settings or retrieval weights reviewable through regression reports.
5. Extend the repeated-topic search run to diverse full documents and concurrent dashboards. Validate production monitoring, deployment rollback and incident response. Require a separate decision before enabling any outbound provider writes.
