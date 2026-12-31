# Retrieval and evaluation

See the [retrieval comparison](retrieval-comparison.md) for written and missing ticket references, access checks, model comparisons and public finance questions.

See the [Westhaven browser evaluation](westhaven.md) for 50 questions scored on answer content, visible evidence, access and recommendations.

## What the test measures

Given a question and a principal, rank authorized current revisions. A successful multi-source retrieval includes every required record among the top five. The benchmark scores document IDs without a model judge. It does not measure whether an answer is correct, whether a comment is useful or whether a customer problem was resolved.

[Ledger generator](../backend/synapse/benchmark_data.py) produces 30 fictional incidents with a fixed seed. Each has a support report, engineering ticket, release note, unrelated account discussion and restricted injection attempt. The benchmark ingests 150 records into a uniquely named temporary tenant. Its reviewer can see 120. The query side uses the same RLS reader and ranking code as the application. The answer key, split assignment and expected IDs are never given to ranking. Case labels are all identical. The tenant is removed in a cleanup transaction.

Each incident has five questions covering an identifier, symptoms, ownership, mitigation and multi-source investigation. The split holds out customers and incidents, with 18 development, 6 validation and 6 test incidents. Queries still share templates. The generator, gold labels and result files are public. Treat this as a regression suite, not blind independent validation. After finding a padding bug through an unrelated query, we re-encoded the corpus and reran every split, including the previously inspected test partition.

## Results

The table uses the [test partition](../evaluations/held-out-results.json), 30 questions across six incidents. Latencies are arithmetic means of one local native run with a warm model. They include the database read and ranking. They exclude browser, synthesis and ingestion. Hardware and concurrent load affect timing.

| Method | Recall@5 | Precision@5 | Recall@10 | MRR@10 | Complete@5 | Mean ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Keyword | .3833 | .1267 | .6889 | .5897 | 6/30 | 9.61 |
| Vector | .5389 | .1933 | .6000 | .7222 | 10/30 | 13.26 |
| Hybrid | .7111 | .2200 | .7889 | .5567 | 15/30 | 13.44 |
| Hybrid + direct entity matches | .7278 | .2267 | .7889 | .7000 | 15/30 | 13.76 |
| Hybrid + entity and relationship expansion | 1.0000 | .3600 | 1.0000 | 1.0000 | 30/30 | 13.67 |

The [missing-links stress run](../evaluations/missing-links-results.json) removes ticket references from all support reports and keeps the same test questions and expected IDs. Complete@5 falls to 15/30 for graph retrieval. The graph's advantage depends on a resolvable issue reference. The next useful experiment is a separately authored corpus with incomplete links, mistaken references, ambiguous ownership and multiple issues per customer.

Recall is the fraction of required IDs found. Precision divides matches by five, even if a method returns fewer candidates. With an average of 1.8 tagged sources per question, .36 is the maximum mean precision on this split. MRR uses the first relevant rank with a zero for no match. Complete@5 requires the entire gold set. The benchmark fails if a restricted ID enters the top ten.

[Development results](../evaluations/development-results.json) · [Validation results](../evaluations/validation-results.json)

## How ranking works

- Each short fixture is one retrieval unit. PostgreSQL ranks an English full-text query over weighted title and body terms. Identifier queries also match structured GitHub numbers.
- The [local encoder](../backend/synapse/embedding.py) downloads a pinned revision of [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) and verifies both file digests. Each record is encoded separately without padding, mean pooled and normalized. pgvector computes exact cosine similarity. The 256-token truncation is suitable only for these short records.
- Hybrid retrieval sums reciprocal ranks with offset ten. Structured ranking adds direct matches for known customer names, aliases and issue numbers. Graph ranking adds bounded traversal from a matched report through a unique issue number to the issue and other messages. No dense or lexical results from unauthorized sources enter the candidate set.
- The [knowledge rules](../backend/synapse/knowledge.py) preserve subject, predicate, object, field, offsets, method class, score and optional validity interval inside each revision. Explicit author and ticket identifiers are verified metadata. Text extraction remains inferred or uncertain. The rule scores are heuristic weights. Time intervals use an exclusive end date. Only current document versions are searched.
- Investigation adds direct lookup for ownership or status questions with an issue number. Other questions use authorized graph ranking and a bounded evidence selection. Exact excerpts and extracted fields point to immutable source revisions. The optional local selector ranks existing passages. Membership is checked again before results are returned.

## Reproduce and improve

```sh
python3 scripts/local.py benchmark --check
python3 scripts/local.py benchmark --split development
python3 scripts/local.py benchmark --split validation
python3 scripts/local.py benchmark --split held-out
python3 scripts/local.py benchmark --split missing-links
```

The check reads the previous development report without overwriting it. A decline greater than .02 in recall@5, complete@5 or MRR@10 for any method fails the check. The other commands replace the named report, including per-query IDs, latency and a generator file digest. Review changes before accepting a new baseline. Add a failing example to the development suite before changing a ranking rule. Preserve the previous test split and create fresh unseen cases for subsequent releases.

The [grounding tests](../backend/tests/test_intelligence.py) check six manually specified cases, citation offsets, temporal transitions, injection attempts, conflict reporting, outage handling and restricted model context. This is limited behavioral coverage. Broader factual accuracy, entity-resolution F1, user satisfaction, workflow cost and production incident recovery distributions remain unmeasured.

See [indexed reads under load](operations.md#indexed-reads-under-load) for a separate test of endpoint latency and access checks.
