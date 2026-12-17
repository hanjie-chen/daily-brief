# Generation

This package implements the pipeline behind `daily-brief generate`: it turns
collected Hacker News stories into a public JSON payload and a
private candidate audit. Its package-level facade is the only import used by
the rest of the application:

```python
from daily_brief.generation import run_generate
```

The package is responsible for stage order, candidate routing and selection,
material preparation, recovery dispatch, summary orchestration, and writing
date-scoped artifacts. Argument parsing and command dispatch stay in `cli.py`.
Article transport and extraction stay in [`article_fetcher/`](../article_fetcher/README.md);
search-based recovery attempts and their validation stay in `recovery/`;
prompts, routes, evidence selection, and model adapters stay in `llm/`; rule-based
collection, scoring, history, and selection stay in `candidates/`; rendering
and publishing stay in `output/`.

## Generation Flow

`run_generate(...)` and `run_retry(...)` use `llm.create_model_backend()` when no backend is injected, matching CLI provider selection through `LLM_PROVIDER`.

`run_generate(...)` runs these stages in order. Each step names the module in
this package that owns it.

1. `pipeline.py`: `time_window.py` calculates the daily collection window in the
   Asia/Singapore timezone.
   The brief label is assigned to every candidate as its summary reference date
   before classification, including preselection roundup summaries. Successful
   retrieval preserves the retrieved page's declared publication date, including
   when classification material is reused. Dates enter private audit and model
   captures without changing the public brief schema.
2. `pipeline.py`: `candidates/hn_client.py` collects recent Algolia stories and hot stories
   from the official Hacker News API. Both sources are required; failure of either
   source aborts the run before date-scoped artifacts are written or replaced.
3. `pipeline.py`: `candidates/selection.py` deduplicates candidates, while
   `candidates/history.py` excludes recently recommended stories.
   `candidates/keywords.py` and `candidates/scoring.py` establish
   the initial core candidates and ranking order.
4. `classification.py`: A bounded set of remaining candidates, including
   keyword-matched HN self-posts, is fetched through `material.py` using the same
   source retrieval and full recovery chain as summarization, then classified
   by article evidence as AI, other core computing, outside the core scope, or
   uncertain. Retrieval and classifier
   failures fail closed for that candidate. Ordinary external articles require
   usable body evidence; HN discussion is not a classification fallback.
   The existing 25-candidate inspection cap still counts retrieval failures;
   ranking and section eligibility thresholds are unchanged.
   The classifier can first route project-sharing, tool-recommendation, and
   practical-experience solicitations as `community_roundup`. Only self-posts
   qualify; informative self-posts and general debates keep the normal route.
   Roundups fetch a bounded HN comment sample, prioritizing top-level answers,
   then receive a second topical classification based on the comments. The
   question provides context only. All self-posts share the existing candidate
   inspection limit, with at most two classification calls per candidate.
5. `classification.py`: Before final selection, roundups must also pass their
   summary call (through `summaries.py`): comments must support at least two
   concrete projects, tools, or practical examples.
   Insufficient comments, uncertain topics, retrieval errors, or model failures
   exclude the item so other eligible candidates can fill the slots. Successful
   overviews are reused after selection, with comment usage recorded in the audit
   and public `generation_info`, without adding a fixed source prefix. This preselection
   work is bounded by the classification pool.
   Confirmed core candidates join one ranked pool. Confirmed outside candidates
   must also satisfy the exploration eligibility rules and are ranked separately.
6. `material.py` (with `recovery/`): External candidates and selected stories share
   one source retrieval policy, including default HTTP and local PDF timeouts.
   For every ordinary selected item, it also obtains one bounded HN discussion sample before summary generation;
   this is independent of external retrieval success or apparent webpage
   sufficiency. A failed or empty discussion sample is recorded and does not
   prevent the remaining material from being summarized.
   the sampler uses request and character budgets without a separate comment-count
   cap. Included top-level/reply counts and the sampler's stop reason are copied
   into private audit and logs, including insufficient samples; public material
   status remains unchanged. The [candidate guide](../candidates/README.md)
   documents sampling order, limits, and stop-reason semantics.
   Material fetched during classification is reused. GitHub issue retrieval includes
   the same bounded recent/linked comment sample in both stages, so reuse
   preserves issue updates without another fetch or summary call. Every fetched public PDF is
   Adobe PDF-to-Markdown first when credentials are configured, with the same
   bounded hard timeout in classification and summary retrieval, conversion
   duration logging, and a logged local `pypdf` fallback.
   CVE record pages use the official API in both stages, retaining structured
   vulnerability facts as webpage body and the original page URL. Classification
   material can therefore be reused without fetching the JavaScript shell.
   Specialized CVE, GitHub, YouTube, HTML, and PDF paths remain behind the same bounded
   retrieval interface; recovery material is accepted only after deterministic
   validation.
   After an eligible source failure exhausts transport recovery, both
   classification and summary retrieval first try `recovery/same_article.py`:
   one title-based Tavily basic query, ten discovery candidates, and at most three unique candidate fetches. Only HN
   is excluded. An independently fetched nonempty title, explicit publisher
   cross-post/republication backlink to the source, and substantive body are
   required. YouTube candidates use the existing captions path and must declare
   narration of that source. Search snippets and bare/canonical backlinks are
   insufficient. After same-article recovery fails, Reuters sources first try
   syndicated copies, then continue to same-event reporting if no copy succeeds
   and the shared budget allows another stage. Other sources proceed directly
   to same-event reporting. This route reuses pages fetched by the same-article
   search before issuing an additional search, while preserving the original
   URL and marking accepted material as `alternate_reporting`. Each completed
   route's audit and the original retrieval failure are retained; successful
   same-article or syndicated recovery stops the sequence.
   Search eligibility covers recoverable HTTP errors, challenges, empty HTML
   extraction, timeouts or interrupted connections, and missing TLS issuer
   information after Jina/Wayback failure. It does not require a known challenge
   vendor; Reuters syndicated recovery likewise has no DataDome requirement.
   Explicit GitHub issue API limits carry `github_api_rate_limited` through
   webpage recovery; exhausted Reader/Wayback recovery with that origin reason
   can also initiate search. A rate limit from Reader/Wayback itself still stops
   search, as do ordinary webpage rate limits.
   Ordinary HTTP 400/401/407/422/429/451, unsafe URLs, failed URL correction, and
   budget exhaustion do not initiate search. Ordinary HTTP 429 honors a bounded
   direct retry, including `Retry-After`, and then leaves the source unavailable.
   `material.py` shares one 120-second cooperative deadline and 24-opener-request
   budget across source retrieval, retries, Reader, Wayback, searches, and all
   recovery candidates. Nested calls reuse it. Socket timeouts are clipped to
   remaining time, and budget checks guard new requests and recovery stages.
   Completed material is validated and retained even after the deadline. Without
   usable material, exhaustion records `retrieval_budget_exhausted` while HN
   material can still support the summary. The deadline cannot preempt CPU work,
   response reads, or injected blocking calls; PDF/YouTube subprocesses keep their
   own limits. Adobe's 300-second conversion limit applies in both classification
   and summary retrieval without a post-success 120-second rejection.
   urllib redirect hops are bounded separately and do not count as additional
   shared requests. HN discussion acquisition and model calls retain their own
   bounds outside this source-retrieval scope.
   Under an active run-level network-recovery scope, unavailable materials are
   observed before being recorded as failures. Source routes and searches keep
   their normal ordering; a successful fallback avoids a long pause. Ordinary
   selected items first collect all available webpage, post, and comment material
   with long waits suspended. Any usable text proceeds to the summary model.
   Only when no material is available and an eligible network failure
   was observed does the task use a shared pause and retry this item's missing
   acquisitions. Completed items remain in memory. Classification and
   comment-led roundups can pause at their required acquisition directly.
   Article and recovery hosts are optional: no single-host error, including
   temporary DNS or route failure, independently spends the shared allowance.
   `NetworkFailures.wait` makes one bounded HN HTTPS check after all available
   material routes fail. Only a transient failure of that check permits a pause;
   a healthy HN response or non-transient check error leaves the item degraded.
   An already observed critical HN failure bypasses the extra check. Suspended
   and standalone material acquisition never probes. A single broken article
   can therefore be skipped without preventing publication of other content.
   Each source-material retry starts a new 120-second/24-request scope; the
   long pause happens outside that scope. The shared run allowance bounds these
   retries across candidates and stages. Without an active recovery scope,
   material acquisition keeps its existing item-level failure behavior.
7. `summaries.py`: Ordinary items make one summary call after material preparation.
   `llm/summarizer.py` presents webpage metadata, extracted webpage material, HN
   self-post text, and the discussion sample as separately labeled inputs. It
   assesses sufficiency across the material supplied to that one call; a semantic
   insufficiency result does not cause a second discussion-fallback call. The
   model returns one integrated summary and its declared sources. Code validates
   source availability and records usage without adding source prefixes or a
   separate comment note. Recorded per-call requested reasoning effort follows the
   summary diagnostics into private audit and optional public generation info;
   no effort is inferred for backends or historical items without a record.
   `community_roundup` remains the exception: its comment-led overview was
   assessed before selection and is reused. An external-source retrieval failure
   never becomes a title- or model-knowledge-based article summary.
8. `content_deduplication.py`: Successful nonempty summaries are compared together
   across both sections, supplied in core-then-outside ranking order. OpenRouter's
   configured summarizer model (medium reasoning) or Gemini's classifier model
   receives only item IDs, titles and summaries. It marks
   repeated core information, while retaining independent analysis or important
   developments from the same event and uncertain cases. For redundant coverage,
   it selects the most complete and informative representative regardless
   of input position; ranking only breaks quality ties. The entire response is
   validated before any deletion; duplicate references may point to any item
   retained in that batch, never self-references, unknown IDs, cycles or chains.
   Unsuccessful summaries are skipped.
   `classification.py` supplies ranked, already-qualified reserves for each
   section. Removed items get `content_duplicate`; each gap is filled from its
   own section without reclassification. Replacement summaries use the existing
   material path, and successful roundup summaries are reused. Later comparisons
   still send the current successful items together, but code only applies a
   duplicate relation if either endpoint is a refill added for that round. New
   items can lose to old or new representatives, and a more informative refill
   can replace a weaker retained item. Old-to-old duplicate decisions are ignored,
   including for refills retained in a previous round. The complete model response
   is validated before this filter; malformed results still fail as a whole.
   Dropped items never
   re-enter the reserve queue. Surviving items keep their section and relative order.
   `CONTENT_DEDUP_MAX_REPLACEMENTS` limits additional candidates to three, hence
   at most four comparisons; exhausted reserves or limits may leave fewer items.
   Comparison failures preserve current items and stop further refills. This
   optional model operation retains short retries but suspends long network
   recovery. Per-item `content_deduplication` audit entries record the decision
   round, status, reference ID, reason, model and error type for every comparison.
   Ignored old-to-old duplicates record `retained`, a null reference, and reason
   `old_to_old_duplicate_ignored`, reflecting the applied outcome.
   References describe that round's decision; a representative can itself lose
   to a later refill in a subsequent round. Final `selected` flags and history
   reflect the completed selection. Logs record timing;
   provider logs retain token/cost usage. Original evidence is not persisted.
9. `pipeline.py`: `output/render.py` serializes the validated public JSON
   and private candidate audit for writing. `candidates/history.py` then records only final selected item IDs. An
   empty selection writes a `.no-content` marker instead of public JSON unless
   network recovery was exhausted, in which case generation fails before
   replacing files. The local JSON retains selected items with unsuccessful
   summaries for retry. Only the publisher filters them out for delivery.

## Retry Existing Items

`daily-brief retry --date YYYY-MM-DD` refreshes selected items whose saved summary,
webpage retrieval, or comment retrieval failed (including insufficient/skipped
summaries). `--item HN_ID` can be repeated to explicitly refresh selected items,
including a successful but unhelpful summary. A previous retry's failed HN post
request also remains eligible. The command requires the matching public JSON and
candidate audit; missing, invalid, or inconsistent inputs fail before retrieval.

`retry.py` loads those two artifacts to preserve selected IDs, section order,
titles, links, original points/comment counts, and recommendation reasons. It
fetches fresh HN submission text, follows the existing selected-item webpage
recovery policy, and retrieves a new bounded comment sample. Ordinary items use
the same four-material summary stage as generation. Selected community roundups
repeat their existing comment qualification and structured overview without
running topic classification or selection again. Historical retry dates determine
the Wayback time window; fetched live pages and discussions reflect the retry time.

A successful summary replaces only that item's public summary/status
and generation diagnostics in the public JSON and candidate audit.
A failed attempt leaves its prior public result and base audit intact; its latest
attempt diagnostics are stored under `last_retry` in the candidate audit. This
single record is replaced on the next retry, not appended indefinitely. HN post acquisition is recorded separately in the candidate audit and public
`generation_info`, so a failed fresh story request cannot appear as an empty post.
The public generation info remains paired with the saved summary when a retry
fails. The summary reference date is the target brief date, not the retry execution
date. Publication metadata comes from the newly retrieved page; unknown dates are
not filled using old metadata. Prompts warn that fresh material does not establish
what was known as of the historical brief date. No raw page, post, comment text, or model-input capture is written. Explicit model
comparison captures remain a separate opt-in workflow.

Writes use atomic file replacement and check for changes to the inputs made while
retrieval was running. Ordinary write errors roll back artifacts already replaced;
this is not a cross-file crash transaction. Retry does not change recommendation
history or publishing state and never publishes. It does not perform content
deduplication or refill; its saved selection diagnostics remain historical.
Use `publish --date YYYY-MM-DD`
separately after checking the local result. No eligible items is a no-op; any
unsuccessful target gives the CLI a nonzero exit status, even if other items update.

## Module Map

| File | Responsibility |
| --- | --- |
| `__init__.py` | Stable package facade: generation and retry entry points, results, and errors |
| `pipeline.py` | Stage order, candidate collection, history exclusion, and artifact writes |
| `retry.py` | Refresh selected saved items, preserve successful results, and replace local artifacts |
| `classification.py` | Keyword routing, bounded topic classification, roundup assessment, and section selection |
| `content_deduplication.py` | Same-day information comparison, representative replacement and bounded section refills |
| `summaries.py` | Selected-item single-call summary loop and summary diagnostics |
| `material.py` | Shared classification/summary source retrieval, recovery dispatch, and bounded HN discussion material |

## Dependency Direction

Keep dependencies directed from the pipeline toward later, lower-level stages:

```text
__init__       -> pipeline, retry
pipeline       -> classification, content_deduplication, summaries
content_deduplication -> classification (selection result only)
retry          -> summaries, material
classification -> summaries, material
summaries      -> material
```

A module must not import a module above it in this list, and no module in this
package imports `cli.py`. `cli.py` imports only the package facade. Other
packages, including `recovery/`, never import this package; this keeps the
dependency graph free of cycles.

## Invariants

- External collaborators (story sources, article fetcher, discussion fetcher,
  search finders, classifier, summarizer, content deduplicator, and model backend) remain injectable
  through `run_generate(...)`, so tests never reach live services.
- Behavioral invariants shared with other packages, such as fail-closed
  retrieval, recovery eligibility, and public/private output boundaries, are
  listed under Core Invariants in the [package guide](../README.md#core-invariants).

## Tests

End-to-end tests run `run_generate(...)` with injected fakes and live in
`tests/generation/`, one file per stage module: `test_pipeline.py`,
`test_classification.py`, `test_material.py`, `test_recovery.py`, and
`test_summaries.py`, and `test_retry.py`. `tests/generation/conftest.py` replaces the default model
backend, article fetcher, and discussion fetcher for every test there; shared
fakes and story builders live in `tests/fakes.py`.

`test_content_deduplication.py` verifies atomic fail-open comparison, refill
ranking/quotas/bounds, later representative replacement, protection from old-to-old
rejudgments, roundup reuse and final-only history.
The PHP advisory/release/foundation fixture uses saved public summaries; its
mocked judgments test orchestration, not live model quality.
Normal model-input
capture includes any additional summary calls but does not replay content
comparison through `evaluate-model`.

- `tests/test_same_article_pipeline.py`: same-article recovery and its hand-off
  to the other recovery routes and to discussion fallback.
- `tests/generation/test_openrouter_pipeline.py`: the real OpenRouter adapter with fake HTTP responses through roundup classification, comment assessment, summary reuse, and rendering.
- `tests/test_gemini_fallback.py` and `tests/test_gemini_backend.py`: summary
  diagnostics recorded by `summaries.generate_candidate_summary(...)` with the
  real Gemini adapter and a fake transport.

During development, run the relevant tests. Before completing a behavior or code
change, run the full suite as required by the repository guide:

```sh
pytest -q tests/generation tests/test_same_article_pipeline.py
pytest -q
```
