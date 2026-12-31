# Retrieval experiments

The main measure is **complete evidence in the first five results**. One missing document makes a multi-source question fail. This measures retrieval. It does not score a generated answer or certify that two records describe the same event.

## 1. Recognize written ticket references

The [extractor](../backend/synapse/knowledge.py) preserves the exact span of references such as “issue 84”, “ticket 84” and “issue no. 84”. Search normalizes them to the same number as “#84”. A quoted mention remains an inference. The workflow authorization check still requires its original evidence.

We rewrote the ticket syntax in the synthetic support reports and assigned half to Gmail and half to Slack. We kept the questions, GitHub tickets, judgments and readers fixed between versions. The original graph retrieved complete evidence for 15/30 questions. The new extractor reached **27/30**. In the three misses, the correct mitigation ranked sixth. The change applies to newly indexed content. Previously stored revisions keep their original annotations.

## 2. Review possible links when there is no ticket number

| Same 30 questions in each run | Graph search | Opt-in review |
| --- | ---: | ---: |
| Original references | 30/30 | 30/30 |
| References written in words | 27/30 | 27/30 |
| References removed | 15/30 | 30/30 |

These six incidents share templates and are spaced predictably. The review results include suggestions that require human verification. **The default missing-link result is still 15/30.**

With a signed-in session, use `POST /api/search` with `{"question":"Who owns the problem Cedar reported?","strategy":"review"}` on data containing that customer. The example name comes from the temporary benchmark. Review is an opt-in API mode. The investigation screen uses the default graph search.

The [review rule](../backend/synapse/review_matches.py) looks for a named customer, separate phrase matches in one GitHub issue's title and description, and a second message that mentions the issue and shares a title phrase. The seven-day window is a heuristic. Conflicting ticket numbers, multiple candidates or missing corroboration prevent a suggestion. The server uses the reader's current visible records. It places suggestions after the first two ordinary results. Use their returned order since scores still describe the underlying graph search.

Suggested results carry `review.verification_required` and the source identifiers for checking the match. No inferred relationship is written to the graph. The planner, automatic answers and actions do not use this mode.

We hid all six target tickets through PostgreSQL reader grants. Without a corroborating record requirement, the initial rule made 4 wrong suggestions on 12 ownership and multi-source questions when all incidents occurred on one day. With corroboration it produced **0/12 wrong suggestions** on that stress test and **0/12** at the original dates. These are the same questions under different conditions. An unrelated ticket and message can still agree by coincidence.

## 3. Compare encoders and reranking

We compared the current [MiniLM](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) with [BGE small English v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5) and used the [MS MARCO MiniLM cross-encoder](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2) to independently rescore the top ten results. All models ran locally. The comparison uses the same weighted PostgreSQL text search, cosine similarity and reciprocal ranks. The BGE run uses the model's query instruction and normalized first-token output. Both encoders use a 256-token limit. Reranking replaces the order of the first ten candidates and cannot recover documents outside that set.

| Method | Original references | Missing references |
| --- | ---: | ---: |
| MiniLM vector | 10/30 | 10/30 |
| BGE vector | 11/30 | 11/30 |
| MiniLM hybrid | 15/30 | 15/30 |
| BGE hybrid | 13/30 | 13/30 |
| MiniLM graph | 30/30 | 15/30 |
| BGE graph | 30/30 | 16/30 |
| MiniLM graph with reranking | 9/30 | 7/30 |
| BGE graph with reranking | 12/30 | 10/30 |

Keep MiniLM and graph ranking as the default. On the original questions, median query encoding took 3.39 ms with MiniLM and 8.07 ms with BGE. Rescoring ten documents added a median 67 ms. These local component timings exclude the browser and document ingestion. The cross-encoder scored documents separately and often demoted evidence needed alongside another record.

## 4. Independent finance questions

The [FiQA records](https://huggingface.co/datasets/BeIR/fiqa) and [test judgments](https://huggingface.co/datasets/BeIR/fiqa-qrels) were created outside this project. Before scoring, we fixed a pool of all 1,706 documents marked relevant to any question in the test file. We took the first 80 questions ordered by the SHA-256 of the question ID. The same document pool was searched for every question. This reduced pool omits many distractors from the full corpus. It tests natural finance language without validating links in enterprise email or chat.

| Method | Complete evidence | Mean recall at five | At least one relevant record |
| --- | ---: | ---: | ---: |
| MiniLM vector | **43/80** | **69.3%** | 68/80 |
| BGE vector | 35/80 | 63.6% | 65/80 |
| MiniLM hybrid | 29/80 | 56.7% | 64/80 |
| BGE hybrid | 29/80 | 56.4% | 63/80 |
| MiniLM hybrid with reranking | 38/80 | 65.9% | 68/80 |
| BGE hybrid with reranking | 34/80 | 60.4% | 63/80 |

Six questions had more than five relevant documents, so only 74 could meet the complete-evidence criterion. Mean recall gives every question equal weight and measures how much of its relevant material appeared in the first five records.

Compared with MiniLM hybrid, MiniLM vector gained 16 complete questions and lost two. Reranking MiniLM hybrid gained 11 and lost two. It cost a median 480 ms to rescore ten finance answers on this machine with other tests running. Simple vector search deserves a separate trial for free-form questions. This sample does not justify changing the default for linked incident investigations.

## Reproduce the checks

The [recorded scores](../evaluations/retrieval-comparison.json) contain aggregate measurements. From the repository root, start the native database and use the existing setup in the [README](../README.md#native-development). The relationship command creates temporary tenants, checks reader access and removes them.

```sh
python3 scripts/local.py benchmark --relationships
python3 scripts/local.py benchmark --check
```

For the optional [model comparison](../scripts/compare_retrieval.py), fetch these pinned public files once. The script checks digests before loading data or models. Both model releases supplied identical tokenizer files. The raw dataset, model weights and individual rankings stay under the ignored local directory.

```sh
mkdir -p .local/retrieval-lab
(
  set -e
  cd .local/retrieval-lab
  bge=https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a
  cross=https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2/resolve/233902d25c440f23af6f7d6e94d2946bac0bee0a
  fiqa=https://huggingface.co/datasets/BeIR/fiqa/resolve/979c07a7cb5ccc6ca009792241fa1250b98055dd
  labels=https://huggingface.co/datasets/BeIR/fiqa-qrels/resolve/252958f2d646e22cab6d0c72dd3f0d5de6d0655a
  curl -fsSL "$bge/onnx/model.onnx" -o BAAI-model.onnx
  curl -fsSL "$bge/tokenizer.json" -o BAAI-tokenizer.json
  curl -fsSL "$cross/onnx/model.onnx" -o cross-encoder-model.onnx
  curl -fsSL "$fiqa/queries/queries-00000-of-00001.parquet" -o queries.parquet
  curl -fsSL "$fiqa/corpus/corpus-00000-of-00001.parquet" -o corpus.parquet
  curl -fsSL "$labels/test.tsv" -o test.tsv
)
PYTHONPATH=backend backend/.venv/bin/python scripts/compare_retrieval.py held-out
PYTHONPATH=backend backend/.venv/bin/python scripts/compare_retrieval.py missing-links
PYTHONPATH=backend uv run --project backend --locked --with duckdb==2.0.1 python scripts/compare_retrieval.py fiqa
```

As a consistency check, the offline MiniLM run reproduced the saved top five in the same order for every vector, hybrid and graph question in both synthetic sets. The external run uses no enterprise records, access grants or graph links.
