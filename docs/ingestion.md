# Incremental ingestion

The Slack and GitHub adapters consume local synthetic JSON Lines recordings. They model different event shapes and share one persistence path. The recordings carry fixture-specific subject lines, timestamps, explicit readers and stable case keys. They are deliberately smaller than live provider payloads.

## What changes

| Recording | Historical events | Later events |
| --- | ---: | --- |
| Northstar Slack | 7 | Create a duplicate report, edit the original, delete the duplicate and replace the Beacon message grants. |
| Northstar GitHub | 3 | Edit issue 1842 and replace the grants on exports issue 908. |
| Meridian Slack | 1 | No later events. Its message shares identifiers with a Northstar record to test isolation. |
| Solstice Slack | 1 | Two dated decisions for the Aurora rollout in one release note. |
| Solstice GitHub | 3 | An issue chain with two handoffs and a restricted dependency. |

History lives in `datasets/sources/{organization}.{provider}.jsonl`. The optional `.changes.jsonl` suffix names the append-only updates. The bootstrap command consumes only history. The sync command consumes the concatenated stream. Readiness describes the last requested import. A ready status alone cannot establish upstream freshness.

## Page consistency

1. [Connectors](../backend/synapse/connectors) map Slack channel and message IDs or GitHub repository and issue numbers to a stable external identity. They check the expected organization and validate timestamped changes. Access operations require an explicit full reader list. An empty list revokes all access.
2. [Sync](../backend/synapse/sync.py) scopes PostgreSQL to one organization and locks one source checkpoint. Concurrent importers of that feed wait and then read the committed offset. Other sources have separate locks.
3. The adapter verifies the hash of previously consumed lines before reading the next page. Rewriting or truncating the consumed prefix fails the page. This check scans the small recordings. A production adapter would fetch outside the transaction and verify a provider continuation token under lock before applying the page.
4. [Persistence](../backend/synapse/ingestion.py) checks each event receipt. Redelivering an identical event is harmless. Reusing its ID with different normalized content fails the page. A distinct event with unchanged text receives a receipt without a new revision. Older changes for a resource are rejected. Equal timestamps use recording order.
5. Creation sets explicit grants. Edits append immutable content revisions while preserving the original occurrence time. Grant changes replace the complete set without rewriting content. Deletion removes grants and marks a tombstone. This version requires creation before deletion and does not support resurrection.
6. Revisions, grants, tombstones, receipts and cursor movement share one commit per page. A caught page error rolls back the page savepoint and persists only a sanitized failure category and status. The command exits unsuccessfully after processing independent sources. A retry starts at the last committed page.

When upgrading from the first milestone, initial creation events adopt existing resources with matching internal and external IDs. Adoption preserves local grants, versions and deletions. It does not reconcile divergent legacy content.

## Availability and recovery

The reader may access evidence only from ready sources. A partial or failed source still appears in the health view for viewers with a matching live grant, but its document contents are withheld. Other sources remain usable. The API process never receives the ingestion password in the supplied launch paths. The ingestion role cannot edit previous revisions, create users or change memberships. It is a trusted process that selects the tenant context and applies grants from trusted fixture metadata.

An abrupt exit before commit leaves the *previous* checkpoint and status intact. That can be a previously ready snapshot. Upstream changes remain unknown until the next successful import. A recorded failure hides content, but a stopped importer cannot announce its own failure. Production use would need independent freshness limits and monitoring. Browsers cannot retract content that has already been delivered.

Use `python3 scripts/local.py test` to reproduce interruption and recovery on fresh databases. The process-death test exits a child after an edit and its receipt, before commit. It checks the unchanged cursor and revision count before retrying. Other tests cover concurrent importers, replacement grants, duplicate deliveries, prefix changes, sanitized errors, legacy adoption and read isolation.

## Boundaries

One tenant has at most one connection per provider. Recorded source synchronization is manual. The browser polls the local read API only. Ingestion uses the pinned local embedding model. Recorded sources run offline. The separate GitHub lab supports explicit read-only imports. The terminal can poll the lab with a device grant. There is no unattended scheduler or webhook service. Workflow execution is a separate worker. The data layer retains historical content after a tombstone for this synthetic exercise. Retention and purge rules belong before a real deployment.

## GitHub sandbox

The optional [HTTP adapter](../backend/synapse/connectors/github.py) and [inventory reconciliation](../backend/synapse/github_sync.py) target a single **private, synthetic** repository. The default demo never contacts GitHub for evidence. The automated HTTP contract tests use a loopback server. The GitHub CLI path was also exercised against a private repository on GitHub with four fictional issues. The GitHub App device flow is still tested with simulated responses.

### Native GitHub CLI lab

This optional path uses a signed-in local GitHub CLI (`gh`). Its credential can have broader privileges than this test needs. The [fixture adapter](../backend/synapse/connectors/github_cli.py) only invokes fixed GET requests for repository metadata and issue pages on GitHub. It passes the numeric repository ID, a sanitized environment and no token. The operator's login stays in the CLI. The adapter replaces issue authors with “Fixture author” before ingestion. Repository names and source URLs still contain the repository owner. Keep lab screenshots and local database files private.

Use a dedicated, user-owned repository named `synapse-fixture-lab` with description `Synapse synthetic connector test. Fictional issues only.` and Issues enabled. Use only unassigned synthetic issues ending with `Synthetic test fixture.` on the final line. The CLI supports private and public fixtures. In public fixtures it ignores pull requests and requires both GitHub’s owner association and the owner’s numeric user ID on each imported issue. Outside submissions and comments are never imported. A private fixture containing a pull request, an assigned or unmarked fixture issue, or a repository that fails validation withholds the snapshot. A marker alone cannot guarantee that the text is synthetic.

After native setup, replace OWNER and 12345 with the repository owner and immutable numeric ID. The first command pins the lab on success. The second refreshes the stored binding.

```sh
python3 scripts/local.py github --fixture-cli --synthetic-repo OWNER/synapse-fixture-lab --repo-id 12345
python3 scripts/local.py github --fixture-cli
```

On macOS the dedicated launcher performs one refresh. A snapshot expires after 15 minutes. The explicit `--watch` option refreshes every five minutes while the command runs. The API and normal launcher never start this polling automatically.

The live Juniper test imported four issues, changed and closed issue #3 in the test repository, imported a single edit and then imported zero changes on replay. The database contained four records and five revisions. The fixture chain is #1 → #2 → #3. Issue #4 records two dated rollout choices and refers to #1. With the same Juniper fixture, local Ollama and native server running, use `uv run --with playwright==1.58.0 python scripts/check_github_lab.py` to check exact citation spans, the next open dependency, the latest rollout decision and a direct ownership question. This opt-in test checks the last successful import. It never writes to GitHub.

### GitHub App device sign-in

Use a dedicated GitHub App installed only on an approved private repository of synthetic issues. Configure read-only Issues and repository metadata, enable the [device flow](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app#using-the-device-flow) and use [expiring user access tokens](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/refreshing-user-access-tokens). Run this from an interactive terminal after native setup, replacing the three placeholders.

```sh
python3 scripts/local.py github --synthetic-repo OWNER/REPO --repo-id 12345 --oauth-client-id YOUR_APP_CLIENT_ID --watch
```

Follow the terminal prompt on GitHub. Only enter a device code you requested. The [device client](../backend/synapse/connectors/oauth.py) accepts the fixed GitHub verification URL, respects the polling interval and backs off on throttling. It requires a refresh token and rotates the pair in process memory. Synapse stores neither token in PostgreSQL. Closing the importer drops its copy. Revocation at the provider is separate.

Omit `--watch` for one inventory. Watch mode pauses five minutes after each successful import and exits on failure. A failure during an inventory withholds lab evidence. A stopped process or an initial authorization failure leaves a prior ready snapshot subject to its 15-minute freshness limit. Restarting device mode requires signing in again. The authorization, rotation and failure tests use simulated responses. This is a read-only importer credential, separate from browser sign-in.

### Alternative single-use import

For an approved synthetic repository, supply a dedicated read-only token in the environment of the single import command. Use repository metadata and issue read access only. Keep the token out of shell history, command arguments, files in source control and server configuration. The provider contract is documented in [Get a repository](https://docs.github.com/en/rest/repos/repos#get-a-repository), [List repository issues](https://docs.github.com/en/rest/issues/issues#list-repository-issues) and [REST pagination](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api).

For example, after native setup, use this in zsh with your sandbox name and numeric repository ID substituted.

```sh
read -rs 'lab_token?Read-only synthetic sandbox token: '
SYNAPSE_LAB_TOKEN="$lab_token" python3 scripts/local.py github --synthetic-repo OWNER/REPO --repo-id 12345
unset lab_token
```

### Inventory and access

Open the workspace with the generated `.local/github-lab_reviewer.key` in a separate profile. The lab is isolated from Northstar, Meridian and Solstice. The adapter does not infer a real organization's membership or issue permissions. Every lab issue is granted to the single synthetic reviewer. No actions can target GitHub.

1. The importer publishes a pending attempt before network I/O. It verifies the pinned repository name, immutable ID and issue availability at the beginning and end. The first successful import pins the connection. The direct HTTP adapter uses a fixed HTTPS host and rejects redirects. In CLI mode gh handles HTTPS. Both modes construct page requests locally and ignore provider-supplied link targets.
2. The inventory requests open and closed issues and skips pull requests. It accepts up to ten pages of 100 entries each, including pull requests, with a size cap per response. The direct HTTP adapter retries transient gateway errors twice. Access failures, rate limits and bad payloads withhold the source. Retry manually when the provider permits.
3. One transaction reconciles the complete inventory. A superseded attempt cannot publish over a newer one. Changed bodies, titles, status and assignee metadata produce revisions. Replaying identical content is a no-op. A missing issue loses its grant. If it returns with the same identity, its grant can be restored. No partial inventory is served.
4. A failed, incomplete or more than 15-minute-old snapshot is unavailable for retrieval. Run the command again to refresh it. This limit still leaves a potential delay between upstream access loss and local expiry. Pagination is not a transactional provider snapshot. Duplicate IDs and moving repository identities abort imports, but a change during page traversal can still temporarily omit an issue. The importer excludes comments, attachments and pull request content.

## Personal source controls

The Integrations page reads source health, timestamps and member-visible record counts. An exclusion is a persistent personal filter on resource versions. It leaves upstream access, import checkpoints and other members untouched. The API cannot change another member's settings. The workflow worker checks the same visibility before dispatch. A transaction-level advisory lock orders scope changes against dispatch for that member. An already completed post cannot be recalled. Excluding a source can make an approved job stale. Re-enabling the provider never grants access beyond the source's own permissions.

## Connector Lab

The read-only [intake command](../backend/synapse/intake.py) uses a separate organization with one synthetic member. Launch the native workspace, then sign in to the lab with `.local/intake_reviewer.key`. Summit's [eight recorded feeds](summit.md#connector-coverage) work without any outside account.

A complete inventory compares the previous visible IDs, titles and bodies with the new snapshot. Missing IDs lose access. Reappearing IDs can regain access. A successful first import pins the source identifier. Pending, failed, incomplete or over-15-minute-old inventories are withheld. An older in-flight request cannot overwrite a newer attempt. The freshness window begins at local import and does not guarantee continued upstream access. Retained revisions remain in PostgreSQL after revocation.

Only use dedicated synthetic test data. The importer reads tokens from the environment and strips them from the API, worker and bootstrap launch environments. Use an isolated terminal and a scoped test credential. These commands assume a token already supplied by a secret manager as `SYNAPSE_SOURCE_TOKEN`. No tokens ship with Synapse.

- **Drive** reads one private, unshared file named `Synapse-Atlas-fixture.txt`. The [metadata and media requests](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/get) must agree on the file identity and metadata before and after download. File contents must end with `Synthetic test fixture.` and be plain text. Run `python3 scripts/local.py intake drive --source-id FILE_ID`. For an operator-verified one-time snapshot, append `--snapshot /absolute/path/to/capture.json`. The JSON fields are `id`, `name`, `mimeType`, `shared`, `modifiedTime` and `content`. A local snapshot is trusted input. Verify access and contents again before any replay. It cannot be used with watch mode.
- **Slack** reads only top-level messages from a dedicated private channel named `synapse-fixture-lab`. The app must be a channel member. The reader verifies [channel metadata](https://docs.slack.dev/reference/methods/conversations.info/) before and after [history pagination](https://docs.slack.dev/reference/methods/conversations.history/). Messages must end with the same synthetic marker. Run `python3 scripts/local.py intake slack --source-id CHANNEL_ID --watch`. Missing markers, partial cursors and repeated pages reject the inventory. Only ten pages of 15 messages are requested. Larger inventories need a different strategy.
- **Polling** is opt-in via `--watch`. The importer waits five minutes between successful snapshots and stops on failure. Short transient failures allow two retries with bounded delays. The operator must renew expired credentials. This process has no external write operation.
- **Slack event notifications** are optional. Supply `SYNAPSE_SLACK_SIGNING_SECRET` to the Slack importer and add `--events-port 18120` to watch mode. The [loopback receiver](../backend/synapse/slack_events.py) accepts POST requests at `http://127.0.0.1:18120/events`. It checks the [Slack request signature and timestamp](https://docs.slack.dev/authentication/verifying-requests-from-slack/), deduplicates the last 1,024 event IDs in memory and coalesces triggers. An event can wake a fresh provider read after a 60-second cooldown. The receiver never treats event text as evidence. Tests use an ephemeral local listener. Slack cannot reach loopback directly. No public relay or hosted listener was provisioned.

### Testing the other pinned readers

The [single-record readers](../backend/synapse/connectors/pinned.py) have synthetic [HTTP contract tests](../backend/tests/test_pinned.py). They do not enumerate workspaces. Each needs a separate operator-supplied read credential for its service, a dedicated synthetic account and an exact source ID. No real inboxes, calendars, Notion pages or Jira projects were used in testing.

Use `python3 scripts/local.py intake SERVICE --source-id ID` with the appropriate credential scoped to that process via `SYNAPSE_SOURCE_TOKEN`. Fixture titles must start with `[Synapse fixture] `. Their plain text must include the line `Project: Atlas` and end with `Synthetic test fixture.`. Records use the identity “Fixture author”. Only the local lab reviewer receives grants. Markers are checked after the response arrives, so verify the fixture and ID before making a request.

| SERVICE | ID and provider endpoint | Supported subset |
| --- | --- | --- |
| gmail | Message ID for [messages.get](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/get) | One unsent plain-text draft in the authenticated account. Rejects trashed mail and MIME parts. A new draft message ID requires a separate binding. |
| calendar | Primary calendar event ID for [events.get](https://developers.google.com/workspace/calendar/api/v3/reference/events/get) | A private, timed event organized by the test account without attendees or recurrence. A cancellation withdraws the local grant. |
| jira | Cloud UUID, underscore, numeric issue ID for [Jira Cloud OAuth routing](https://developer.atlassian.com/cloud/jira/platform/oauth-2-3lo-apps/) and [Get issue](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/) | An issue in the synthetic SYN project. Only summary, status, description and update time are requested. |
| notion | Page UUID for [page metadata](https://developers.notion.com/reference/retrieve-a-page) and [block children](https://developers.notion.com/reference/get-block-children) | A Name title property and top-level paragraphs. Up to eight pages of 50 blocks. A changed revision, duplicate block or unsupported child invalidates the inventory. Archived and trashed pages withdraw access. |

The Notion adapter pins the [API version](https://developers.notion.com/reference/versioning) in request headers. The readers do not follow redirects, persist tokens, refresh provider credentials or send messages. Authenticated live testing is still needed for these adapters.
