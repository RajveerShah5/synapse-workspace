# Investigations, project reviews and operations

## Trace the Aurora launch

With Synapse running, sign in as Solstice's Riley using the [native or Docker instructions](../README.md#try-the-aurora-launch-investigation). The [source recordings](../datasets/sources) contain three GitHub issues and one Slack decision log.

| Try this in Investigate | What to check |
| --- | --- |
| Can we ship Aurora? | The planner checks the release decision and blocking issues together. Switch to Knowledge and back to keep the investigation open. Reloading or changing the available evidence resets it. |
| What is blocking Aurora? | The planner finds one starting issue, #451. Rollout depends on migration verification in #452, which depends on the recovery drill in #453. |
| What blocks #451 and what was decided? | Expand the trace and open the citations. The current release decision requires a verified restore and a rollout in one region. |
| Select **Follow up on #451** and ask “Who owned it on March 19?” | Platform owned the rollout after the March 10 transfer from Research. Delivery took over on April 2. |
| What was decided for Aurora on March 20? | Start a new question without a follow-up selection. The March 17 decision to release to all pilot accounts applied until April 3. |
| Compare owner and status of #451 and #452 | Check the two sets of claims independently. |
| Ask “What blocks #451?” in Sam's separate session | Sam can read the reference in #452. The answer cannot verify #453 or cite its private contents. |

![Dependency investigation with source citations and the plan trace](screens/plan.png)

The [planner](../backend/synapse/planner.py) uses deterministic routing by default, a breadth-first queue and a six-issue budget. It can use a named project, an explicit ticket or a revalidated prior issue. It warns on ambiguous lookups, cycles along the current path and exhausted budgets. For a project root or decision, the planner examines up to 500 visible current GitHub issues and decision records. It warns and skips that match if the inventory is larger. Explicit issue lookups still use the issue number. The planner has no write tools. A separate reviewed workflow handles the [Acme escalation](execution.md). Local model selection is optional for ordinary passage retrieval.

The [extractor](../backend/synapse/knowledge.py) recognizes explicit project and dependency lines, dated decision entries and ownership transfers. Start dates are inclusive and end dates exclusive. A later decision supersedes an earlier entry in the same source. Other sources can disagree. Historical answers reconstruct what the **currently visible revision says** about a date. They cannot reconstruct the user's access or knowledge at that past instant. References and titles inferred from arbitrary prose can be missed.

## Optional local planning

In Investigate, open **AI options** and select **Plan with local Ollama** or send `plan_with_model: true` to `POST /api/investigate`. The [router](../backend/synapse/planning.py) sends only the question to the local model. Its output must contain exactly two Boolean fields, `dependencies` and `decisions`. The model cannot choose identifiers or create new tools. Explicit dependency and decision requests take priority. Other questions must include a relevant timing or choice cue before the corresponding model suggestion can change the route. The server checks the session again after inference and resolves evidence under the viewer's permissions. A malformed plan or unavailable model falls back to the built-in rules. When a speculative plan finds no records, the planner can retry once using scoped retrieval without draft privileges. An explicit decision query still abstains on missing evidence. Some short ownership and status questions bypass model routing entirely.

The model can misclassify a question. Inspect the trace for the selected checks, latency and token counts. The separate passage selection option uses authorized excerpts only for ordinary retrieval. The dependency walk adapts to returned records and can recommend checking an open prerequisite whose own prerequisites are closed. Unresolved evidence or conflicting claims suppress that recommendation. The result does not authorize a rollout.

## Optional GPT planning

### Use a ChatGPT plan locally

This connection follows [OpenAI’s local project guide](https://developers.openai.com/siwc/token-sharing-open-source). Use the native launcher on your own machine at [127.0.0.1](http://127.0.0.1:8010/#investigate). The Docker and hosted paths do not enable this flow. A hosted product needs its own approval.

1. In [ChatGPT Settings → Usage](https://chatgpt.com/settings/usage), disable **Allow other apps to use credits after reaching your usage limit** to stay within your included allowance. Synapse cannot check that setting. The allowance is shared with other eligible tasks. You can set an app limit after connecting.
2. Sign in with your local Synapse member key. Open **AI options → Continue with ChatGPT**, use your normal browser to sign in at OpenAI and allow **Use your ChatGPT plan**. Connect before typing a question because the redirect reloads the page.
3. Select an available model and click **Run once with ChatGPT**. The server checks the selected model against the account catalog. The request includes `chatgpt_model` with the model slug and one of the two GPT modes described below. No API key is required. A failed plan request never retries with a billed key.
4. **Disconnect** clears local tokens and requests revocation. Signing out of Synapse also requests revocation. If revocation fails, remove the app in ChatGPT settings. Reconnect after a server restart or a new Synapse session.

The [loopback connection](../backend/synapse/chatgpt.py) uses PKCE, a single-use ten-minute state bound to the browser and Synapse session, and a signed OpenID identity. Only the installation ID, issued registration ID and a hash of the verified subject persist under `.local/chatgpt`. Each local member reuses one account registration. Access and refresh tokens stay in the server process. Avoid sharing the runtime directory, sign-in URLs or callback URLs. Keep access logging disabled. [Connection tests](../backend/tests/test_chatgpt.py) use synthetic identities and a simulated provider.

### Separate API key option

The native API disables the billed key option unless both server settings are present. `GET /api/ai` reports availability to the current signed-in member. It reveals neither the configured member nor the key. Availability indicates local configuration only. It cannot confirm a balance or model access.

- Set `SYNAPSE_OPENAI_VIEWER` to one synthetic member such as `westhaven:ada` and provide `SYNAPSE_OPENAI_API_KEY` through the server process environment. Keep the key out of source files, browser settings and shared logs. Restart the native launcher to apply changes. Remove the settings and restart to disable access.
- The configurable default is `SYNAPSE_OPENAI_MODEL=gpt-5.4`. It needs the [Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create) with [structured output](https://developers.openai.com/api/docs/guides/structured-outputs/) and low reasoning effort. The app does not reuse a ChatGPT session, the Codex login or a generic API key.
- [API billing is separate from ChatGPT](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform). This feature cannot enforce a free-credit balance. Leave it disabled for a zero-spend deployment. No API key is required for the local tests.

### What a run shares

**Run once with GPT** and **Run once with ChatGPT** request planning with `gpt: "plan"` on `POST /api/investigate`. It sends only the question as user data. GPT can suggest checking dependencies and dated decisions. The application decides which checks to execute. Direct lookups and project calculations can skip OpenAI entirely.

Opting into excerpt selection uses `gpt: "plan_and_select"`. When passage selection applies, a second request contains the question and up to 12 authorized excerpts of at most 600 characters each. Follow-up questions can include the resolved issue number. Only use synthetic inputs. This option resets after submission. Pressing Enter or clicking **Investigate** always uses a local path. GPT and Ollama flags cannot be combined on the same request.

The [adapter](../backend/synapse/models.py) sets `store: false`, sends no tools, and accepts only a typed plan or up to four validated passage indices. A failed plan falls back to built-in rules without retrying or sending passages. The trace shows attempted requests and available token counts. Cost is unknown when a call was attempted. Session and evidence checks still apply and GPT has no write permissions.

The [contract tests](../backend/tests/test_gpt.py) simulate HTTPS responses, including access denial, timeouts, malformed output and provider errors. These tests cannot verify live credentials, pricing or model quality.

## Private review workflows

[Overview](http://127.0.0.1:8010/#overview) groups authorized records by the synthetic case label. Alerts and reviews are computed from visible revisions. There is no external notification delivery.

- **Alerts** flags blocked work, unassigned issues, conflicting claims within a record, differing decisions across records, uncertain causes and ownership changes. Acknowledge a specific revision, reopen it or mute a rule. The navigation badge shows pending alerts. The visible app refreshes periodically and on return.
- **Project status** shows the evidence behind blocked counts, ownership and current decisions. Approve a private snapshot or withdraw approval. The server fingerprints the summary and its ordered evidence, including revision IDs. A changed snapshot has no matching approval unless that exact snapshot was previously approved.
- **Onboarding** saves personal reading progress per source revision. A revised item needs review again.

The [overview API](../backend/synapse/overview.py) rebuilds allowed controls before accepting a change. PostgreSQL filters the append-only event history by organization and member. A stale conflicting edit returns HTTP 409. Reload to inspect the current evidence. Retrying the same saved state is idempotent.

## Operating checks

Open **Integrations** to inspect execution health. The authenticated `GET /api/operations` endpoint exposes a shared worker heartbeat and personal counts of pending, overdue, completed and failed or stale workflows. Workers normally update the timestamp every five seconds. A gap of 30 seconds marks the worker offline. A heartbeat alone cannot prove a particular job succeeded. Check workflow history and receipts. If offline, inspect the launcher output and restart the stopped worker with `python3 scripts/local.py worker` when running the components separately.

The API returns `X-Request-ID` and logs the matched route template, elapsed milliseconds, status and request ID. Investigation telemetry uses counts and timings. POST requests require a declared size of at most 64 KiB. Investigations recheck the session and evidence after the potentially slow model call. The [GitHub importer](ingestion.md#github-app-device-sign-in) runs separately and has no permission to post comments.

Run `python3 scripts/local.py test` for the [restore drill](../backend/tests/test_workflows.py) and [session tests](../backend/tests/test_sessions.py). The drill interrupts the workflow after a synthetic receipt exists but before final acknowledgement. A member signs in and opens the interrupted run. The test dumps the isolated database, excluding session, key and heartbeat data, then restores into a new database on the same cluster. Before restarting the worker it compares fingerprints of every row in nine tables covering memberships, grants, resources, revisions including embeddings, sync checkpoints and events, workflow payloads, audit events and receipts.

The drill resets liveness and expires the lease. The worker must recover the original receipt, finish the run and leave exactly one sandbox comment. The restored API must refuse the old cookie and access key. The test provisions a fresh key, verifies that a stale tab binding fails, then reads the authorized evidence and checks that restricted records remain inaccessible. Reusing a pre-restore key during provisioning would make that key valid again. Issue fresh keys after recovery. This drill uses the existing cluster roles. Production backups, off-site recovery, external destination guarantees and recovery time targets remain untested.

## Indexed reads under load

Run `python3 scripts/local.py scale` after [native setup](../README.md#native-development). The [harness](../backend/synapse/scale.py) creates a temporary PostgreSQL database, loads 100,000 generated records, tests eight concurrent authenticated clients, drops the database and replaces the [latest result](../evaluations/scale-100000.json). The short CI run uses 2,000 records, 48 requests and four clients.

Each full run checks 480 requests across two disjoint sets of grants. Each route receives 80 allowed and 80 denied lookups. The harness verifies the expected record IDs or absence of results. A denied detail lookup must return 404. The table shows 95th-percentile latency in milliseconds and overall throughput for local runs.

| Run | Record detail | Catalog query | Issue investigation | Requests/s |
| --- | ---: | ---: | ---: | ---: |
| [Before indexing](../evaluations/scale-before-indexes.json) | 80.51 | 2445.01 | 211.56 | 10.26 |
| [After indexing](../evaluations/scale-after-indexes.json) | 74.79 | 115.39 | 124.77 | 130.29 |
| [Repeat with session recheck](../evaluations/scale-100000.json) | 75.17 | 111.09 | 111.50 | 141.12 |

The original catalog query scanned many records under row-level security. [Migration 0013](../backend/migrations/versions/0013_catalog.py) indexes issue numbers and stores searchable terms per revision. The catalog narrows candidates by one long term, verifies the whole query against the newest visible revision and returns at most 20 matches. This costs additional storage and ingestion work. The permission check still applies to every term.

These measurements use FastAPI TestClient and PostgreSQL, unique search terms and direct issue questions. They exclude network, browser rendering, embedding generation and language model inference. The full evidence list, overview, graph ranking and semantic search still target small workspaces. Common terms, many revisions and production traffic need separate tests. See [retrieval evaluation](evaluation.md) for the independent ranking comparison.

## Semantic search under load

Run `python3 scripts/local.py scale --semantic` to load a disposable database and exercise `POST /api/search`. Each of two users can read half the 100,000 synthetic records. The harness embeds six document templates with the local MiniLM encoder, repeats them with distinct issue IDs, generates real query embeddings and measures six sequential requests per method. It checks the access partition of all six results on each request. Users, templates and questions are fixed. Results include FastAPI TestClient, PostgreSQL and Python processing and exclude network, browser and generation time.

| Mean request latency | Vector | Hybrid | Graph |
| --- | ---: | ---: | ---: |
| [Original implementation](../evaluations/semantic-before.json) | 2,088 ms | 2,019 ms | 2,984 ms |
| [After optimization](../evaluations/semantic-100000.json) | 1,410 ms | 1,414 ms | 2,186 ms |

The [SQL ranker](../backend/synapse/ranked_sql.py) computes the keyword and vector ranks using authorized current revisions and fetches full evidence only for winning IDs. The [graph path](../backend/synapse/retrieval.py) extracts ticket numbers from the query once, avoiding a separate regular expression search for each ticket. All 108 returned records in each run passed the access check and matched the expected repeated topic. This is a throughput-cost experiment on deliberately repetitive data. It cannot measure entity resolution, multi-hop accuracy or performance on 100,000 distinct long documents. Graph ranking still loads the visible records into memory. See the [separate quality benchmark](evaluation.md).
