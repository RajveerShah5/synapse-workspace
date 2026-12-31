# Synapse

**A local, permission-aware investigation and execution workspace for support engineers.** Trace a recurring Salesforce incident from a customer report to a prior mitigation, an open issue and its current owner. Inspect the evidence, edit an escalation and approve a comment in a synthetic tracker.

![An Acme investigation with citations, evidence and a recommended action](docs/screens/investigation.png)

## Open this checkout on macOS

After [native setup](#native-development), double-click [Synapse.command](Synapse.command) in Finder. It starts the API and workflow worker together and opens [Synapse](http://127.0.0.1:8010). Keep the terminal open. If Synapse is already running, the launcher opens the existing workspace.

Choose **Or open a .key file**. Press **⌘⇧G** in the file picker and paste the full path printed by the launcher. The default support engineer's file is `.local/northstar_maya.key` inside this checkout. The keys are generated locally. Keep them private and out of source control. Use a separate browser profile or private window with `.local/northstar_noah.key` to compare permissions.

[Knowledge explorer](docs/screens/knowledge.png) · [Private meeting agenda](docs/screens/meetings.png) · [Integration settings](docs/screens/integrations.png)

### Try the six-month freight company case

Sign in with `.local/westhaven_ada.key` and ask “Compare Lantern revenue from March to April.” Open the first citation to check the ledger. Try “Can we roll out Keel this week?” as Ada and then as Ben in a separate browser profile using `.local/westhaven_ben.key`. [Review all 50 questions and the Chrome results](docs/westhaven.md).

### Investigate a revenue change across eight sources

Open [Investigate](http://127.0.0.1:8010/#investigate) with `.local/summit_lee.key` or Docker's `SYNAPSE_KEY_SUMMIT_LEE`. Ask “Why did Atlas revenue change?” Compare the two monthly totals and the conflicting renewal policies. Save and rate a question, then try `.local/summit_kai.key` in a separate browser profile. Kai cannot see the ledger or email. [Walkthrough and connector coverage](docs/summit.md) · [Private lab setup](docs/ingestion.md#connector-lab) · [Phone view](docs/screens/summit-phone.png)

![Atlas revenue comparison with eight synthetic sources](docs/screens/summit.png)

### Try the Aurora launch investigation

Open [Overview](http://127.0.0.1:8010/#overview) with `.local/solstice_riley.key`. Choose a blocked-work alert, inspect the project status report and try the private onboarding checklist. In **Investigate**, ask “What blocks #451 and what was decided?” Expand the trace to follow three tickets and a Slack decision. Select **Follow up on #451**, then ask “Who owned it on March 19?” Compare the answer with the current owner. Try the same investigation as `.local/solstice_sam.key` in another browser profile to see what happens when a dependency is inaccessible.

[Investigation plan](docs/screens/plan.png) · [Alerts](docs/screens/overview.png) · [Private report](docs/screens/report.png) · [How it works and how to test it](docs/operations.md)

### Live GitHub lab

A separate native test connects to one private repository containing only fictional issues. See [GitHub lab setup](docs/ingestion.md#native-github-cli-lab). After the first successful CLI import, double-click [Synapse GitHub.command](Synapse%20GitHub.command) to refresh that repository and open Synapse. Use `.local/github-lab_reviewer.key` in a private window. The ordinary launcher remains offline.

With Ollama running, open **AI options** and check **Plan with local Ollama** and ask “Is Juniper ready to ship? What must happen first and what rollout policy did we choose?” The tested Juniper scenario traces a release through migration checks to a completed restore. A dated decision calls for a one-site pilot. [Planning limits](docs/operations.md#optional-local-planning)

## Run with Docker

Use Docker with Compose v2 or newer and Python 3. First setup downloads dependencies and a pinned local embedding model. The generated credentials stay in an ignored file. Keep the file with the database volume.

```sh
python3 scripts/compose_env.py
docker compose up -d --build
docker compose run --rm bootstrap python -m synapse.sync
```

For Docker, paste the value of `SYNAPSE_KEY_NORTHSTAR_MAYA` from the generated `.env` file into the access key field. Native and Docker keys are separate. Open [Synapse](http://127.0.0.1:8010), [workflows](http://127.0.0.1:8010/#workflows) or the [API reference](http://127.0.0.1:8010/docs). Stop with `docker compose down`. Set `SYNAPSE_PORT` if 8010 is occupied.

**Use only synthetic data on loopback.** Each browser session is bound to a member. Reviewed workflow writes stay in the local PostgreSQL sandbox. Slack and GitHub recordings work offline after setup. The [optional GitHub reader](docs/ingestion.md#private-github-sandbox) is disabled until explicitly invoked. No external account or subscription is required for the demo. For Aurora in Docker, use the generated `SYNAPSE_KEY_SOLSTICE_RILEY` instead.

### Five-minute walkthrough

1. Open **Investigate**. The opening Acme question uses the same read API as a typed question. Inspect the March session failure, mitigation and subsequent recurrence. The cause of the April failures remains unconfirmed.
2. Click a numbered citation. The source dialog highlights the exact passage in its revision. Select a relationship to see its supporting text, extraction type and validity.
3. Ask “Who owned Acme on March 12 and who owns it now?” Compare Integrations with Platform. Ask “Who is assigned to #1842?” to see the direct lookup path in the trace.
4. Return to the Acme investigation. Select **Prepare escalation**. Inspect the audience and both source references, edit the comment and save a new revision. **Approve and post to sandbox** authorizes the exact displayed revision. Watch the worker produce the receipt and execution history.
5. Open **All evidence** to filter by case, provider or substring. In **Knowledge**, select Acme and follow #1842. Toggle past ownership to see the change on March 20. Noah can see a release note mentioning the issue. His account cannot read the issue.
6. In **Meeting prep**, choose a case, check topics in the order you want to discuss them and save the private agenda. Reload to verify persistence. Each excerpt opens its supporting record.
7. In **Integrations**, inspect the last attempt, the last successful import and your visible record count. Excluding a source removes its records from your own searches, investigations, meetings and workflow evidence. Re-enable it to restore your normal scope.

[Review screenshot](docs/screens/review.png) · [Completed workflow](docs/screens/complete.png) · [Execution and recovery](docs/execution.md)

### Measured result

Across 30 synthetic test questions, the top five graph-assisted results contained every required source for 30 questions. Hybrid search did so for 15 and vector-only search for 10. Removing ticket references from the customer reports dropped the graph result to 15. These figures measure retrieval on generated cases with shared templates. They say little about real-world accuracy without representative data.

[Benchmark methodology, limitations and raw results](docs/evaluation.md)

## Native development

Requirements are macOS or Linux, Python 3.13, uv, Node 24 or 26, npm, and PostgreSQL 16 with the pgvector extension files installed for that server. Put the PostgreSQL binaries on PATH. No system database service is needed.

```sh
export PATH="$(brew --prefix postgresql@16)/bin:$PATH"  # Homebrew only
uv sync --directory backend --locked --python 3.13
npm ci --prefix frontend --ignore-scripts
npm run build --prefix frontend
python3 scripts/local.py init
python3 scripts/local.py sync
python3 scripts/start.py
```

The launcher starts the API and worker in sequence. To run them independently, use `python3 scripts/local.py serve` and `python3 scripts/local.py worker`. Approved runs queue until a worker is available.

Rotate a native member key with `python3 scripts/local.py rotate --viewer northstar:noah`. Rotation invalidates all existing sessions for that member. The replacement key is written to the same file. For additional details see [accounts and sessions](docs/architecture.md#accounts-and-sessions).

| Viewer | Before sync | After sync | Test |
| --- | ---: | ---: | --- |
| northstar:maya | 9 | 9 | Support engineer and default reviewer |
| northstar:noah | 5 | 3 | Two Beacon grants revoked, no private Acme report |
| northstar:sarah | 10 | 10 | Platform lead with a restricted record |
| meridian:maya | 1 | 1 | Different tenant with overlapping IDs |
| solstice:riley | 4 | 4 | All three launch issues and the decision log |
| solstice:sam | 3 | 3 | Decision log and first two issues only |
| summit:lee | 8 | 8 | All Atlas recordings |
| summit:kai | 6 | 6 | No ledger or email |

The launcher initializes its own Unix-socket PostgreSQL cluster and caches the checked model files in `.local/`. Data persists across restarts. Stop the worker and API processes with Ctrl+C, then run `python3 scripts/local.py stop`. Rebuild after frontend changes.

### Optional local planning and passage selection

The default answer uses structured facts and reference-linked extracts. To enable local passage selection on the native host, use an installed Ollama model. With `llama3.2:3b` already present, run the following in a separate terminal, open **AI options** and check **Select passages with local Ollama**. An alternative local model can be configured with `SYNAPSE_OLLAMA_MODEL` before starting the API.

```sh
OLLAMA_HOST=127.0.0.1:11439 OLLAMA_NO_CLOUD=1 ollama serve
```

Run `python3 scripts/check_session.py --model` with the API and Ollama running to verify a local response and check its citations against the original records. The model can suggest dependency and decision checks from the question. It can also select existing passage indices from authorized evidence. It cannot write the comment, authorize tools, construct SQL or override access. If unavailable, the trace reports the fallback. The Compose network has no host model bridge. The MiniLM embedding model runs locally in both deployments.

### Optional GPT planning

For a personal local installation, open **Investigate → AI options → Continue with ChatGPT**. Check [ChatGPT usage settings](https://chatgpt.com/settings/usage) and turn off app credit overages before using your included allowance. Approve plan use, choose a model and select **Run once with ChatGPT**. The question goes to OpenAI. Sharing excerpts requires a separate checkbox for that run. Regular searches, examples and Ollama stay local. The separately billed API option is disabled by default. [Setup, data boundaries and testing](docs/operations.md#optional-gpt-planning)

## Verification

```sh
python3 scripts/local.py test
python3 scripts/local.py benchmark --check
python3 scripts/local.py benchmark --relationships
uv run --with playwright==1.58.0 playwright install chromium
python3 scripts/check_session.py
uv run --with playwright==1.58.0 python scripts/check_ui.py
uv run --with playwright==1.58.0 python scripts/check_explorer.py
uv run --with playwright==1.58.0 python scripts/check_meetings.py
uv run --with playwright==1.58.0 python scripts/check_integrations.py
uv run --with playwright==1.58.0 python scripts/check_overview.py
uv run --with playwright==1.58.0 python scripts/check_summit.py
uv run --with playwright==1.58.0 python scripts/check_westhaven.py --split all --out .local/westhaven.json
uv run --with playwright==1.58.0 python scripts/check_workflow.py
python3 scripts/local.py scale --records 2000 --requests 48 --concurrency 4
python3 scripts/local.py scale --semantic --records 2000
```

The first command creates and drops isolated test databases. The second compares development ranking metrics with the saved baseline. The third checks [relationship matching and hidden tickets](docs/retrieval-comparison.md). Browser checks use the running native server and synthetic test accounts after sync. The meeting check saves a two-item agenda for Maya. The integrations check temporarily excludes GitHub for Noah and restores it. The overview check expects a fresh Riley profile and exercises acknowledgements, preferences, signoff and reading progress. The workflow check needs a worker and creates one synthetic comment. The [CI workflow](.github/workflows/ci.yml) covers native checks and a Compose smoke test. Hosted jobs are opt-in and require both Actions and the repository variable `SYNAPSE_ENABLE_HOSTED_CI=true`. They are disabled in the private project to avoid runner charges. The [search load report](docs/operations.md#semantic-search-under-load) describes the separate 100,000-record tests.

## Technical guide

- [System architecture and threat model](docs/architecture.md)
- [Synthetic Slack and GitHub ingestion](docs/ingestion.md)
- [Retrieval, graph and evaluation](docs/evaluation.md)
- [API and execution guarantees](docs/execution.md)
- [Planning, project reviews, operational checks and load results](docs/operations.md)
- [Milestones and roadmap](docs/roadmap.md)

The [backend](backend/synapse) contains the FastAPI application, connectors, indexing, retrieval, policy and worker. [Migrations](backend/migrations/versions) define persistence and access policies. The [React client](frontend/src) contains overview, investigation, knowledge, meeting, integration, review and evidence views. [Source fixtures](datasets/sources) and [evaluation labels](evaluations) remain separate.
