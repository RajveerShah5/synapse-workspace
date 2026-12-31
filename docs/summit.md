# Summit investigation guide

[Desktop screenshot](screens/summit.png) · [Phone screenshot](screens/summit-phone.png) · [Normalized inputs](../datasets/sources) · [Browser test](../scripts/check_summit.py)

## Investigate the Atlas renewals

Open [Investigate](http://127.0.0.1:8010/#investigate) after [native setup](../README.md#native-development). Use **Or open a .key file** to select `.local/summit_lee.key`. For Compose use the corresponding generated `SYNAPSE_KEY_SUMMIT_LEE`. Run these checks in order.

1. Ask “Why did Atlas revenue change?” Compare the March total of $120,000 and the April total of $96,000. The difference is a $24,000 decline, or 20%. Select the ledger citations to inspect both amounts. Postponement and a missing export appear in related records. The evidence cannot establish their contribution to the decline.
2. Compare the April 18 Drive instruction with the April 19 Notion checklist. The first requires a successful reconciliation. The second says to reopen immediately. Inspect **Overview** for a warning that the decisions differ. Different statements can be complementary. A reviewer must resolve the discrepancy.
3. Ask “Which teams are affected by Atlas?” Follow the Billing and Finance records to #721. Search **Knowledge** for “Lumen Labs” to see the linked customer and original text. Only curated aliases and case or spacing variants are grouped automatically.
4. Choose **Save question**, rate the answer and reload. Filter **Needs review** to revisit incomplete or incorrect results. Selecting an entry restores its prompt and optional issue context. Run it to get a fresh answer.
5. Open a private window with `.local/summit_kai.key` or Docker's `SYNAPSE_KEY_SUMMIT_KAI`. Ask the same revenue question. Kai has six records and no access to email or the ledger. There should be no total, percentage or saved question from Lee.
6. As Lee, exclude Notion in **Integrations**. The cross-source warning and saved questions relying on that record disappear. Restore the source to repeat the test.

## How the workflow works

The [project analysis](../backend/synapse/business.py) reads current revisions under row-level security. It requires one named project and limits the review to 32 matching records in a workspace with at most 500 candidate records. It compares two specified months or one named month with its preceding calendar month. Without a period it uses the two latest ledger months. Missing periods or ambiguous years prevent calculation. It uses integer USD amounts and decimal percentages. A zero prior value has no defined percentage. Contradictory amounts prevent calculation. Ledger text from a different source cannot set a financial total. An impact question omits financial figures. The result is read-only.

[Private saved questions](../backend/synapse/history.py) hold the prompt, record identifiers and revisions, optional issue context, time and rating. Saving is opt-in. Repeated saves for the same evidence and prompt reuse the entry. A hidden or revised dependency suppresses the saved question. Restoring identical grants can make an unchanged entry visible again. Clear history deletes hidden entries too. Each member retains at most 100 entries. The read policy in the API hides entries after 30 days and the worker purges expired entries and browser sessions hourly. Removing a saved question does not delete source revisions, audit history or backups.

Ratings are a private review queue. Review the evidence before turning a failure into a new synthetic regression case. The software does not train on prompts or automatically change model weights or permissions.

## Connector coverage

| Source | Implemented and exercised | Limit |
| --- | --- | --- |
| Slack | Synthetic message history and changes, private-channel reader and signed event listener tested with simulated requests | A live Slack app and delivery endpoint remain unverified |
| GitHub | Recorded fixtures plus a private repository read through the signed-in CLI | GitHub App device sign-in uses simulated grants in tests |
| Drive | A private text file was uploaded, retrieved through the connected Drive tool, then ingested as a snapshot in Connector Lab | The standalone bearer-token reader has simulated HTTP tests |
| Gmail | Single-draft reader with a synthetic base64url body and subject | No attachments, multipart mail or mailbox access |
| Calendar | Private single-event reader with simulated responses | No recurring event expansion or calendar access |
| Jira | Single-issue reader for a synthetic project with status and paragraph descriptions | No live site access |
| Notion | Pinned page reader with simulated block pagination and revision checks | No live workspace or nested blocks |
| Ledger | Synthetic monthly amounts | No real financial database connection |

See [pinned reader setup](ingestion.md#testing-the-other-pinned-readers) for the isolated lab. Summit always uses recordings. Its accounts and source identifiers are independent of the private connector labs. The [snapshot adapters](../backend/synapse/connectors/workspace.py) accept a trusted envelope containing the local organization, provider, event, timestamp, action and explicit creation grants. They reuse the page checkpoint, deduplication, versioning and exclusion logic described in [ingestion](ingestion.md).
