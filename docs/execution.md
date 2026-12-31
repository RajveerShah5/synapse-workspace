# Escalation execution

## Boundary

The one permitted destination is a simulated internal comment on Northstar's platform issue 1842. The simulator stores a receipt and body in PostgreSQL. It has a separate commit from the workflow's completion marker. It is useful for testing process death and idempotency, without any external communications. Only a draft for the allowlisted report and issue can be created. A new incident or destination requires a policy change.

The proposal renderer extracts bounded quantities and the report date. It requires the customer reference, ticket reference, current team, assignee and open status. Untrusted text cannot set the target. Free-form edits by the reviewer are allowed and are their responsibility. The application checks the audience of the two cited records, not the provenance of every word manually entered.

## Protocol

```mermaid
stateDiagram-v2
    [*] --> review: create
    review --> review: edit / increment revision
    review --> rejected
    review --> approved
    review --> cancelled
    approved --> review: edit
    approved --> cancelled
    approved --> executing: lease
    executing --> executing: expired lease
    executing --> retry: transient failure
    retry --> executing: backoff elapsed
    retry --> review: edit
    retry --> cancelled
    executing --> stale: evidence or access changed
    executing --> failed: invalid approval or exhausted retries
    executing --> completed: receipt confirmed
```

- Every decision locks its run and checks the expected revision and digest. The digest covers the tenant, requester, destination, body, revision and source-version map. It is an integrity check under the trusted database, not a signature. Editing clears the approval. The approval event records the reviewer and digest. Rejection and cancellation are terminal. Once a worker claims a run, cancellation cannot recall a dispatched operation.
- A worker claims one available job using a row lock with SKIP LOCKED and a fresh 20-second lease. A stale worker cannot finalize a replacement lease. Transient failures defer by 2, 4 and 8 seconds. A fourth reported failure is terminal. An abrupt exit is recovered by lease expiry. The dashboard retains failed runs for inspection.
- The worker locks source checkpoints with the fixed policy function, checks the viewer's role and grants, compares source revisions, verifies the content digest and approval event, then commits a sandbox comment. The tracker accepts one comment per workflow UUID. A retry after the comment commit reads the receipt and completes the run. Creating a new workflow UUID represents a new operation.
- The local transaction model does not provide exactly-once effects on real services. A future transport needs its own durable key or reconciliation path. If receipt lookup cannot establish the outcome, withhold retry and require human review.

## Private meeting preparation

Meeting prep is a separate local workflow. The service groups current, authorized records by case, selects up to five recent suggestions and pairs each with a question and a source excerpt. Questions use templates based on source type and issue status. Each excerpt includes its original field offset, record and revision. Users can select up to twelve topics in order. Cases with more than 100 visible records are outside this small-workspace implementation.

Saving writes a private, versioned selection. It never sends a calendar invitation or a message. The server compares all visible revisions with the reviewed set and rejects a stale save or a competing edit with HTTP 409. Later reads reconstruct the agenda from current evidence. If the visible set changes, the user gets new suggestions and a warning. If the entire case disappears, the old agenda is hidden.

## API

Use [OpenAPI](http://127.0.0.1:8010/docs) for request shapes. All POSTs require the custom header `X-Synapse-Action: review`. After login keep the session cookie, read `session` from `GET /api/me` and send it in `X-Synapse-Session` for all evidence, source, meeting and workflow calls.

| Endpoint | Use |
| --- | --- |
| POST /api/session/login | Exchange a generated member key in the JSON field `key` for a session cookie |
| POST /api/session/logout | Revoke the current cookie |
| GET /api/me | Signed-in membership, organization and session binding |
| GET /api/briefs | Private meeting suggestions and current saved selections |
| POST /api/briefs | Save a case name, reviewed revision, full evidence map and ordered selected IDs |
| POST /api/sources/{provider} | Set the current member’s `included` boolean |
| GET /api/sources | Visible source status and last successful page time |
| GET /api/evidence | Latest authorized records, newest first |
| GET /api/evidence/{resource_id} | Current record. Missing and forbidden return the same 404 |
| POST /api/search | Question and strategy, returning up to six ranked records |
| POST /api/investigate | Question with optional local model flags or [one-time GPT mode](operations.md#optional-gpt-planning). Returns cited findings, evidence, uncertainty, recommendation and trace |
| GET /api/workflows | Latest 100 personal runs with event history. Body and receipts are hidden when evidence is no longer current or accessible |
| POST /api/workflows | Client-generated UUID and the two exact source revisions. Reuse the same UUID when retrying a request |
| POST /api/workflows/{run_id} | Action, revision and digest. Include a body only for edit |

Use the source IDs and revisions returned by the investigation. The browser displays the exact payload before review. An attempt to approve an older revision returns 409. A stale proposal should be replaced by a new investigation.

## Reproduce crash recovery

```sh
python3 scripts/local.py test
```

The [worker tests](../backend/tests/test_workflows.py) start a child process which claims the approved run, commits a sandbox comment and exits abruptly with code 72. The test verifies the lease prevents immediate reclamation, advances the lease deadline in its disposable database, and checks that the second attempt recovers the same receipt with exactly one comment. This does not measure elapsed recovery time. A separate [ingestion test](../backend/tests/test_sync.py) terminates a process before page commit and verifies both content and checkpoint rollback.

The two code paths exercise different failure boundaries. Only the destination's unique operation key and receipt query prevent duplicate delivery after its independent commit. No model is involved in a retry.
