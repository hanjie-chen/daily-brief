# Daily Brief Python Package

This directory contains the Daily Brief application logic. This guide describes
the package's entry points, data flow, module boundaries, and cross-cutting
invariants. User-visible behavior belongs in the [root README](../../README.md),
product intent belongs in [the product document](../../docs/product.md), and
function-level behavior belongs in the code and tests.
For a system overview, retrieval/recovery flows, and diagnostic entry
points, see [the architecture guide](../../docs/architecture.md).

## Entry Points

- `__main__.py` runs the primary CLI through `python -m daily_brief`.
- `cli.py` parses the `daily-brief` commands for generation, publishing, and
  model evaluation and dispatches them. It contains no pipeline logic.
- `daily_run.py` runs scheduled generation and publication in one process through
  `daily-brief run`, with one shared `network_recovery.py` allowance. Standalone
  commands retain their existing short retries.
- `generation/` implements generation and targeted retry of saved selected items. Start at its
  [guide](generation/README.md) for changes to stage order, selection, material
  retrieval, recovery, or summary fallback.
- `candidates/keyword_evaluation.py` provides the corpus collection and replay
  utility used to evaluate production keyword matching. It can be run through
  `python -m daily_brief.candidates.keyword_evaluation`.

## Generation Flow

`cli.main()` uses `llm.create_model_backend()` to construct the configured production model backend before calling
`generation.run_generate(...)`, so configuration errors fail before external
collection. The [generation guide](generation/README.md) describes each pipeline
stage: candidate collection, classification and selection, material retrieval and
recovery, summaries, and artifact writes.

`generation.run_retry(...)` refreshes the materials and summaries of selected
items from an existing public brief and its audit, without rerunning selection or
saving raw evidence. It preserves prior results on failure and records only the
latest retry diagnostics. See the [generation guide](generation/README.md#retry-existing-items).

Publishing is a separate, explicitly targeted operation. Both scheduled and
manual publication use `output/publisher.py`. It validates the entire local brief
(including nonempty summary text), then sends only items with an explicit
`generation_info.generation.status` of `success`, in their original sections and
order. A failed material fetch does not invalidate a successful summary.
Missing generation info is not evidence of success. One successful summary
suffices; none in a nonempty selection raises `PublishError`. Filtering leaves
the local files intact for retry. Only successful delivery records the hash
of the bytes sent; `--force` bypasses only the hash check.
Publishing reads `PUBLISH_URL` and `PUBLISH_TOKEN`; model selection reads
`LLM_PROVIDER`. Configuration no longer accepts the previous `DAILY_BRIEF_`
environment names.

## Module Map

Each package with its own guide lists its files there.

| Path | Responsibility |
| --- | --- |
| `__init__.py` | Package marker; the project version is declared in `pyproject.toml` |
| `__main__.py` | `python -m daily_brief` entry point |
| `cli.py` | Command-line parsing and command dispatch |
| `daily_run.py` | Scheduled generation and publication with a fixed date and shared recovery scope |
| `network_recovery.py` | In-memory temporary-network classification, bounded pauses and material-failure observation |
| `config.py` | Timezone, topic vocabulary, quotas, thresholds, and scoring limits |
| `models.py` | Shared story, candidate, retrieval, and model-diagnostic structures |
| `time_window.py` | Daily collection window |
| [`generation/`](generation/README.md) | Generation pipeline behind `daily-brief generate`: stage order, routing, material, and summaries |
| [`candidates/`](candidates/README.md) | Rule-based collection, keyword matching, scoring, history, and section selection |
| [`llm/`](llm/README.md) | Prompts, evidence excerpts, summary sufficiency, the Gemini/OpenRouter adapters, and model evaluation |
| [`article_fetcher/`](article_fetcher/README.md) | Bounded public article retrieval, extraction, and Jina/Wayback fallbacks |
| [`recovery/`](recovery/README.md) | Search-based recovery after the original source is blocked |
| `output/__init__.py` | Stable facade for rendering, public payload validation, and publishing |
| `output/render.py` | Public JSON and private candidate-audit serialization |
| `output/generation_info.py` | Safe projection of per-material acquisition, declared sources, and actual model diagnostics |
| `output/public_schema.py` | Public payload contract shared by generation and publishing |
| `output/publisher.py` | Website delivery, retry, and local success state |
| `output/artifacts.py` | Atomic local text artifact replacement |
| `pdf_workers/__init__.py` | Import-free package for PDF workers run as `python -m` subprocesses |
| `pdf_workers/adobe_pdf_extractor.py` | Resource-bounded Adobe PDF-to-Markdown worker |
| `pdf_workers/pdf_extractor.py` | Resource-bounded local PDF text worker |

## Package Dependencies

```text
cli             -> daily_run, generation, llm, output
daily_run       -> generation, output, network_recovery
generation      -> candidates, llm, recovery, article_fetcher, output
recovery        -> article_fetcher
llm             -> article_fetcher (model evaluation's extracted-text limit only)
article_fetcher -> pdf_workers
every package   -> config / models / time_window as needed
network clients -> network_recovery (standard-library-only leaf)
```

Dependencies point one way. `cli.py` and `daily_run.py` import `generation/`; nothing imports
`cli.py`; `candidates/` and `output/` may use the shared network recovery module,
and `pdf_workers/` remains independent. Keep new code on the same side of these arrows; a package that needs
something from a package above it usually means the code belongs in
`generation/`.

## Core Invariants

These rules span several packages. Rules that belong to one package, such as
Jina Reader retries, summary model fallback, or same-article audit fields, are
listed only in that package's guide.

- Hacker News fields, article content, captions, URLs, and source metadata are
  untrusted input. They remain behind an explicit prompt boundary and cannot
  supply instructions to the model.
- All network, subprocess, document, and extracted-text work remains bounded,
  and every fetched URL, including redirects, passes public-address validation
  in [`article_fetcher/`](article_fetcher/README.md). Specialized transports and
  recovery paths must not weaken these controls.
- Classification and summarization share source retrieval, recovery, timeouts,
  budgets, and date bounds. Classification material is reused after selection.
  Ordinary external articles require usable body evidence for classification;
  HN discussion cannot replace it. Self-post and community-roundup evidence
  rules remain separate. A recovery path is eligible only for its documented failure
  conditions, cannot recurse, and must validate both source identity and usable
  material before model input is created. Missing or ambiguous evidence fails
  closed.
- Ordinary selected-item summaries receive separately labeled available webpage
  metadata, extracted webpage text, HN self-post text, and one bounded HN
  discussion sample in a single model call. The output is one integrated summary
  with model-declared source usage for audit and public generation info; no fixed source
  prefixes or comment appendix are added. The model may omit noisy discussion;
  it must not turn a bounded sample into community consensus or present it as
  source text. Empty or failed material sources do not suppress the others.
  Failed external retrieval never produces a title-only article paraphrase.
  Product-level summary requirements are defined in [the product document](../../docs/product.md).
- Before generation writes artifacts, successful summaries undergo a same-day
  information comparison across both sections, using only item IDs, titles and
  summaries. Repeated core facts without substantive additions lose to the most informative
  representative, regardless of input position; original rank only breaks
  quality ties. Independent analysis of the same event remains eligible.
  Qualified same-section reserves can fill the
  gaps, with at most three replacement candidates. Invalid or failed comparisons
  retain current items and never spend scheduled long network pauses. A more
  informative refill can replace a previously retained item. Later rounds apply
  only duplicate relations involving a refill added for that round; prior
  retained items cannot be removed by a new old-to-old judgment. The
  generation guide documents ordering, diagnostics and the refill boundary.
  History stores only final selections; retry does not rerun this stage.
- Candidate collection is run-scoped: either required source failing aborts the
  run. After collection succeeds, classifier, article-retrieval, and summarizer
  failures are item-scoped and retain distinct local and audit states.
- Scheduled `run` shares six ten-minute pauses across all stages. A temporary
  network failure resumes the current operation without restarting successful
  work or resetting model costs. Material fallbacks are tried before long waits;
  every new material attempt retains its own retrieval limits. Exhaustion stops
  long waits, not publication or short retries. An empty selection after
  exhaustion fails instead of writing a normal no-content marker. Progress
  is held in memory only. See the architecture guide for the supported failures
  and command boundaries.
- HN, model and publishing operations use the critical-service retry policy.
  DNS resolution failures (`EAI_AGAIN`, `EAI_NODATA`, `EAI_NONAME`, and
  `EAI_FAIL`) share the bounded allowance: unavailable names or addresses can
  also result from upstream DNS or proxy failures. Even a genuinely missing
  critical-service name can spend at most the six shared pauses. Invalid DNS
  call parameters (flags, address family, service, socket type) do not trigger
  pauses; certificate, authentication, rate-limit and content errors retain
  their existing handling.
  Optional material failures (including DNS and route errors) cannot alone spend
  shared pauses. After allowed fallbacks yield no usable material, one bounded
  HN HTTPS check must also fail transiently before a pause is requested. An
  observed critical-service failure needs no extra check. Available material
  bypasses the check; a healthy HN response keeps failures item-scoped. This
  checks a workflow dependency, not global network health.
- Public JSON retains the compatibility section keys `ai` and `non_ai_hot`.
  The website displays the core section as 技术精选; its display label is
  independent of the schema keys.
- Public JSON and private audit data have different trust and compatibility
  boundaries. Public output uses the strict schema in `output/public_schema.py` and never
  exposes raw provider diagnostics, recovery URLs, or private evaluation material.
- Schema v2 items use `generation_info` for public generation diagnostics.
  The renderer emits it for every item; it remains optional in validation.
  The retired public item field `provenance` is neither emitted nor accepted.
  Private retrieval diagnostics remain in the candidate audit. Generation info
  separates webpage, HN post, and HN comment
  acquisition from model-declared source usage and summary generation. It uses
  exact nested objects, allowlisted statuses/reasons, nullable source declarations,
  and a nullable ASCII model identifier (at most 128 characters). Summary generation
  optionally includes `reasoning_effort` (`none`, `minimal`, `low`, `medium`,
  `high`, or `xhigh`; null is accepted) from recorded call diagnostics. Missing
  history or backends with no recorded effort omit it; defaults are never inferred.
  It never exposes
  raw provider errors, recovery URLs, or model-generated insufficiency prose.
  Successful summaries without declared usage export null; unsuccessful summaries
  export an empty source array. A fetched but insufficient roundup comment sample
  remains an acquisition success when nonempty. Retrieval success does not imply
  generation success. Retry records HN post failure separately from an empty post.
  Failed retries preserve the prior public summary and generation info together.
  Items without generation info remain valid; no values are inferred.
  Deploy the accepting website before enabling generator output with new fields.
  GitHub issue API acquisition records `github_issue`, and CVE record API
  acquisition records `cve_api`, in private diagnostics;
  public generation info maps it to the existing `direct`
  method, without extending the website's enum contract.
  The private `github_api_rate_limited` recovery reason projects to the existing
  `rate_limited` generation-info reason.
  A final `wayback_no_capture` failure projects to the public
  `archive_unavailable` generation-info reason. Deploy website support for this
  reason before publishing payloads that use it; historical `unknown` reasons
  are not backfilled.
  Response download size failures retain the public `response_too_large` reason;
  the website must accept this reason before these payloads are published.
  This does not change retrieval limits, recovery eligibility, or summary status.
- Public JSON replacement and no-content marker writes are atomic. A no-content
  marker cannot hide an existing invalid public payload, and publishing never
  scans or catches up old dates implicitly.
- Credentials come only from process environment variables and must not enter
  artifacts, logs, fixtures, model-evaluation data, or Git. Configuration is
  documented in [`.env.example`](../../.env.example).
- Tests are deterministic and do not call live Hacker News, retrieval, search, or
  model-provider services. Real article bodies and captured model inputs remain
  under Git-ignored `data/` paths.

## Common Change Paths

- Core-topic recognition: `config.py` -> `candidates/keywords.py` -> `llm/topic_classifier.py`
  -> `generation/classification.py`.
- Ranking or quotas: `config.py` -> `candidates/scoring.py` -> `candidates/selection.py`
  -> `generation/classification.py`.
- Article material: the relevant transport or extractor -> `article_fetcher/`
  -> `generation/material.py` or `recovery/`
  -> `llm/summarizer.py` -> `generation/summaries.py`.
- Summary quality: `llm/summarizer.py` -> the model adapter -> relevant orchestration
  and rendering tests.
- Generated or published data: `output/render.py` -> `output/public_schema.py`
  -> `output/publisher.py`
  -> `generation/pipeline.py` or `cli.py`.

Keep external calls injectable and update tests at the boundary whose behavior
changes. Follow the repository [contributor
instructions](../../AGENTS.md) for documentation and verification requirements.
