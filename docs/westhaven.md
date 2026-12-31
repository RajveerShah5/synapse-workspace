# Westhaven Freight investigation review

Westhaven is a fictional freight operator working on a carrier cutover, returns, invoice recovery and night dispatch from January through June 2026. Eight recorded feeds contain 59 events, including two edits and one access change. The operations director can see 56 records, the release engineer 49 and the support specialist 46. Replaying the eight feeds left every checkpoint ready with no duplicate changes.

## What failed

“Compare Lantern revenue from March to April” returned a plausible $9,000 decline from May to June. The corrected chart shows March at $96,000 and April at $84,000, a $12,000 decline of 12.5%. A request for an unavailable month now returns a warning.

| Original Chrome view | Corrected Chrome view |
| --- | --- |
| ![Wrong months in the original comparison](screens/westhaven-before.png) | ![Requested months and corrected totals](screens/westhaven-after.png) |

Other misses included a historical team change, superseded decisions, unassigned tickets and release plans that lost their starting issue when the workspace grew. The planner now checks visible issues and decisions independently of the top search results. It withholds a recommendation when a required dependency is inaccessible.

On the [first full run with Ollama](../evaluations/westhaven-ollama-first.json) question 34 failed. The local model suggested a dependency check. The app took “east gate” as a release cue and followed tickets instead of showing the two reports of 47 missing manifests. Removing the ambiguous cue fixed that case with the same model.

## Results

| Chrome run | Development | Held back | Citation spans | Median check |
| --- | ---: | ---: | ---: | ---: |
| [Original default](../evaluations/westhaven-before.json) | 26/40 | Unused | 399 | 127 ms |
| [Final default](../evaluations/westhaven-after.json) | 40/40 | 10/10 | 473 | 116 ms |
| [Final local AI enabled](../evaluations/westhaven-ollama.json) | 40/40 | 10/10 | 456 | 844 ms |

The final runs used the same machine and ran consecutively. Each time includes submitting a question, checking the screen and opening the first citation when present. Both modes returned findings for 44 questions. With both local options enabled, the server used Llama 3.2 3B for 37 plans and eight passage selections. Structured routes can skip inference. Default mode remains the faster choice on this set.

The [50 questions and expectations](../evaluations/westhaven.jsonl) cover ownership, decisions, finance, releases, evidence and access. The same author created the questions and source records. The first 40 were used during development. The other ten were first run after those fixes, then repeated for verification. They are now regression cases.

The [runner](../scripts/check_westhaven.py) checks source visibility, revision, quote offsets, answer text and specified facts, warnings, actions or totals. In Chrome, it checks rendered findings, citation controls, the first highlight and specified chart deltas. A pass can still include tangential background or place the answer late in a timeline. These results cannot predict accuracy on a real company's records.

## Reproduce locally

Follow the [native setup](../README.md#native-development) and start the workspace. The first command checks all questions in Chrome. The second also needs the [local model server](../README.md#optional-local-planning-and-passage-selection). Omit `--browser` for the API checks using a Chromium login.

```sh
uv run --with playwright==1.58.0 python scripts/check_westhaven.py --browser --split all --out .local/default.json
uv run --with playwright==1.58.0 python scripts/check_westhaven.py --browser --local --split all --out .local/model.json
```

For manual review add `--inspect .local/answers.json` to save responses across all three synthetic roles. Leave that file outside version control.
