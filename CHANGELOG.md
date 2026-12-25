# Changelog

## 0.25.0

- Add `InferenceClient.model_roles()` for `GET /v1/model-roles` (configured
  smaller/coding/remote roles, workloads, routing policies).
- Add `InferenceClient.resolve_routing()` for `POST /v1/routing/resolve`
  (resolve role/workload/policy to a routing decision without execution).

## 0.24.0

- Absorb the vendored downstream service contracts as flat, opt-in
  submodules of `jarvis_core`: `domain` (service enums/models; the
  service-end `TaskStatus` subclass lives here), `interfaces`,
  `registries`, `policy_scope`, and `exceptions`. New top-level lazy
  exports (PEP 562, so `import jarvis_core` stays dependency-free):
  all contract names plus `WorkflowTaskStatus` (alias of
  `domain.TaskStatus`) and `AdapterCapabilityRegistry` for the two
  exported names that already exist in core with different meanings
  (`TaskStatus` in `teams`, `CapabilityRegistry` in `capabilities`).
  The tenant-isolation `Scope` and policy `ToolPermission` remain
  module-qualified (`jarvis_core.domain.Scope`,
  `jarvis_core.policy_scope.ToolPermission`) because those names
  already mean other things in core (`quality.Scope`,
  `policy.ToolPermission`).
- New stdlib-only skeleton `jarvis_core.task_status.TaskStatus`: one
  shared task-lifecycle base that services subclass with their own
  member values (`teams.TaskStatus` at the receiver end,
  `domain.TaskStatus` at the service end), with per-service terminal
  sets via a post-class `TERMINAL` assignment and `is_terminal`.
  `teams.TaskStatus` values and public API are unchanged.
- The service-contract submodules require `pydantic` and are never
  imported eagerly; runtime dependencies of the package remain empty.
  Test-only deps (pydantic, httpx, pytest-asyncio) added to
  requirements-dev. Moved contract tests now live in
  `tests/test_domain_contracts.py`, `tests/test_policy_scope.py`,
  `tests/test_registries.py`, and `tests/test_task_status_skeleton.py`.

## 0.23.4

- Clear the full ruff ruleset across `src`, `tests`, and `scripts`
  (95 findings → 0) and widen the CI lint gate from the critical subset
  (`E9,F63,F7,F82`) to the full check. Mostly mechanical (import sorting,
  collections.abc annotations, unused-import removal) with hand fixes:
  `reliability` re-exports restored after an F401 auto-fix removal,
  narrowed exception handling in `credentials.is_valid_key`, documented
  isolation boundaries in redaction/keepalive/resilience/telemetry,
  `TRY004` sites keep the published `ValueError` contract. No API or
  behavior changes; all 272 public `__all__` names verified resolvable.

## 0.23.3

- `InferenceClient.stream` deadline is now an **idle** deadline (reset on
  every received line) instead of a total wall-clock deadline. Long
  generations that keep producing chunks are no longer capped by total
  duration; stalls between chunks still time out, and the response-size
  cap still bounds total output. This makes streaming usable for big
  tasks whose single turn legitimately runs for many minutes.

## 0.23.2

- `retry_call` resolves its default sleeper (`time.sleep`) at call time
  instead of binding the function object as a def-time default argument.
  Behavior is unchanged in production; tests that patch `time.sleep`
  now intercept backoff sleeps (previously they burned real delay —
  e.g. a 14s test in ai-stack). Explicit `sleep=` injection unchanged.

## 0.23.1

- Restore the `extra_markers` parameter of `scrub_secret_env` (caller-supplied
  additional sensitive-name markers, matched case-insensitively). The change
  was included in the locally built 0.23.0 wheel used for consumer
  verification but was missing from the committed 0.23.0 release content;
  0.23.1 is otherwise identical to 0.23.0.

## 0.23.0

### Added

- **Fernet credential encryption** (`jarvis_core.credentials`): `FernetCipher` (encrypt/decrypt/prefixed formats, key generation/validation) and `derive_key_from_passphrase` for legacy passphrase-derived keys. `cryptography` is imported lazily at construction time only, preserving Core's dependency-free import surface. Promoted from the three incompatible per-service implementations (AI Stack BYOK, Forge credentials, Newsroom secrets).
- **Top-level exports completed**: `execution_evidence`/checkpoint types, `KeepAliveOpener`/`default_opener`, protocol `ERR_*` constants, and the credentials helpers are now importable from `jarvis_core` directly (previously submodule-only or omitted).

### Fixed

- `TokenLedger` persistence: `to_dict()` now serializes actual reservations under `"reservations"` (previously wrote only a totals dict under `"reserved"`, while `load()` read `"_reservations"` — reservations were silently lost across save/load). `load()` accepts both new and legacy layouts.
- `protocol.Usage.from_mapping` delegates tolerant parsing to `providers.normalize_usage` (nested cached/reasoning counters, non-numeric coercion), preserving wire fields (`cost_usd`, `currency`, `estimated`).

### Changed

- `contracts.CapabilityDescriptor` is now an alias of canonical `protocol.Capability` (identical name/version/features + `supports()` semantics) so the two capability vocabularies cannot drift.
- `compile_context`/`ContextItem`/`CompiledContext` moved from `reliability` to `context` (reliability re-exports them); token estimation now uses `estimate_tokens` instead of a `len//4` heuristic.
- Internal persistence sites (calibration, failure memory, tracing, telemetry, artifacts, token ledger) share one atomic-write helper (`_persistence`): crash-safe tmp+replace instead of in-place truncation.
- `AGENTS.md` now explicitly blesses the adopted boundary exceptions (shared gateway client, sandbox argv construction, opt-in file stores, lazy cryptography) so future additions are judged against a written rule.

All additions are additive for consumers on 0.22.x (only the TokenLedger save format gains a key; loads remain compatible both ways).

## 0.22.2

### Fixed

- `redaction.RedactingFilter` now also scrubs exception tracebacks: formatters render `exc_info` after filters run, so the filter pre-formats and redacts `exc_text` (and redacts any pre-set `exc_text`), closing a leak where secrets in exception messages reached handlers unredacted.
- `url_safety.validate_public_url` maps invalid ports to a clear `ValueError("URL port is invalid")` instead of leaking urllib's bare port-parsing error.
- `sse.format_sse_frame` normalizes CR/LF/CRLF line endings in data before framing, so embedded carriage returns cannot corrupt frame boundaries.

## 0.22.1

### Fixed

- `url_safety.validate_public_url` now also rejects multicast resolved addresses (`is_global` accepts multicast ranges) and unwraps IPv4-mapped IPv6 addresses before classification, so mapped-private targets are rejected on every supported Python version (3.12's `is_global` does not reliably classify `::ffff:0:0/96`). Matches the stricter Forge SSRF validator semantics.

## 0.22.0

### Added

- **Password hashing** (`jarvis_core.passwords`): canonical PBKDF2-HMAC-SHA256
  `hash_password`/`verify_password`, promoted from the Forge and Newsroom copies.
  Verification additionally accepts both legacy stored formats still in service
  databases (Forge's fixed-iteration hex-salt format and bare SHA-256 hex) and
  fails closed on malformed/hostile stored values (bounded iterations/digest).
- **SSRF-safe URL validation** (`jarvis_core.url_safety`): `validate_public_url` /
  `is_public_url` unifying the AI Stack and Forge guards at the stricter
  semantics (scheme/credential rules, localhost/.local/metadata hostnames,
  fail-closed DNS, every resolved address must be global). `allow_private=True`
  skips DNS checks for tests/local targets.
- **Pure-ASGI middleware** (`jarvis_core.asgi`): `CorrelationMiddleware` (echoes
  only `safe_request_id`-validated ids, generates uuid4 hex otherwise, stamps
  both response headers) and `SecurityHeadersMiddleware` (nosniff/DENY/
  no-referrer without overriding explicit values). No framework imports.
- **Retry executors** (`jarvis_core.resilience`): sync `retry_call` and async
  `retry_async` with exponential backoff, injectable sleep, retry predicate,
  and `on_retry` hook for logging/metrics. Promoted from Forge's `retry_async`,
  AI Stack's transient-retry helper, and Newsroom's inline telegram backoff loops.
- **Log redaction helpers** (`jarvis_core.redaction`): stdlib `RedactingFilter`
  (scrubs formatted message + exc_text in place) and duck-typed structlog
  processor `redact_log_event`. Promoted because service logging pipelines
  (structlog/JSON/stdlib) previously shipped without a redaction stage.
- **SSE formatting** (`jarvis_core.sse`): `format_sse_frame` (id/event/data with
  CR/LF/NUL validation) and `format_sse_comment`, complementing the 0.21.0 parser.
- **Text chunking** (`jarvis_core.text`): `chunk_text` with boundary-aware mode
  (paragraph/line/space preference, never truncates; promoted from Newsroom's
  Telegram splitter, fixing its tiny-limit progress edge) and overlapping
  sliding-window mode (Forge RAG semantics), plus optional `max_chunks` refusal.
- **SearXNG parsing** (`jarvis_core.search.parse_searxng_results`): maps
  SearXNG JSON payloads onto `SearchResult` with the existing validation,
  dedupe, and bounding.
- **Richer usage normalization** (`jarvis_core.providers`): `ModelUsage` gains
  additive `cached_tokens`/`reasoning_tokens` fields; `normalize_usage` extracts
  nested prompt/completion detail counters (Forge semantics) and coerces
  non-numeric values to 0 instead of raising.

All additions are additive: every 0.21.0 public API remains available unchanged.

## 0.21.0

### Added

- **W3C trace context** in `jarvis_core.http_headers`: `TRACEPARENT_HEADER`,
  `safe_traceparent` (canonicalizes valid `traceparent` values, rejects malformed,
  zero-id, and reserved-version (`ff`) values), and `traceparent_for` (explicit
  inbound context wins; otherwise a stable trace id derived from a caller seed with
  a fresh span id per request). Promoted from identical copies in Jarvis CLI and Forge.
- **Circuit breaker** in `jarvis_core.resilience`: thread-safe `CircuitBreaker` with
  `CircuitOpenError`, single-trial half-open probing, optional trial timeout, and
  `abandon_trial()` for outcomes that were never reported. Promoted from the
  jarvis-inference gateway implementation; existing `ProviderHealth`/`ProviderPool`
  behavior is unchanged.
- **Sliding-window rate limiter** (`jarvis_core.rate_limit`): in-memory,
  thread-safe `SlidingWindowRateLimiter.check_and_hit`/`peek` returning a
  `RateLimitDecision` with accurate `retry_after_seconds`; rejected hits are not
  recorded. Persistence stays with each service.
- **SSE frame parser** (`jarvis_core.sse`): transport-neutral `iter_sse_frames`
  yielding `SSEFrame` values from decoded lines (multi-line `data:`, `id:`, `event:`,
  comments, CRLF, end-of-input flush).
- **Credential environment scrubbing** (`jarvis_core.env.scrub_secret_env`): drops
  credential-bearing variables (name markers, exact sensitive names, URL-embedded
  credentials) unless explicitly allowed. Promoted from Jarvis CLI subprocess hygiene.
- **OTLP bootstrap** (`jarvis_core.telemetry.configure_otel`): idempotent, lazy
  OpenTelemetry SDK configuration when an endpoint is configured; a no-op otherwise,
  preserving the dependency-free JSONL fallback.
- **Webhook HMAC helpers** (`jarvis_core.keys`): `hmac_sha256_hex`, `sign_hmac_sha256`,
  and fail-closed `verify_hmac_sha256` for provider webhook signatures (e.g.
  WhatsApp `X-Hub-Signature-256`, signed outbound webhooks). Channel integrations
  themselves (Telegram/WhatsApp clients and webhook routers) intentionally stay in
  their services: they are provider-specific and need HTTP stacks, while these
  primitives are provider-neutral.

All additions are additive: every 0.20.0 public API remains available unchanged.

## 0.20.0

### Changed

- Corrected release certification documentation to name the published 0.20.0 artifact instead of the superseded 0.19.0 preparation note.
- Artifact hygiene: temporary validation/soak evidence is retained for 3 days and SBOMs/release handoff artifacts for 7 days; PR runs and duplicate matrix jobs no longer upload test reports, stale artifacts were purged, and release handoffs upload only distribution files/checksums rather than whole build trees. Uploads remain best-effort so artifact quota cannot fail CI. Immutable release assets stay on GitHub Releases.

### Added

- **Protocol v1**: canonical, transport-neutral Agent/Inference protocol v1 in
  `jarvis_core.protocol` with version negotiation, header constants, normalized
  `Usage`, `EventEnvelope`, `ProtocolError`, `TenantContext`, and capability
  extraction helpers.
- **Contracts export**: exported protocol constants/helpers from `jarvis_core`
  public API and kept `contracts` backward-compatible.
- **Contract tests**: added `tests/test_protocol_v1.py` covering negotiation,
  header parsing, capability extraction, usage normalization, and envelope
  shapes.

## 0.19.0

### Added

- **CORE-19**: dependency-free shared service primitives: `env_*` helpers,
  `generate_api_key`/`hash_api_key`/`keys_equal`, `redact_text`/`redact_value`,
  `ErrorEnvelope`/`error_payload`, and `bearer_token`/`safe_request_id`. The
  inference gateway, Forge, AI Stack and Jarvis CLI now inherit these common
  implementations instead of duplicating them. `tracing.redact` delegates to the
  shared redaction primitive and preserves its existing key-masking behavior.

## 0.18.1

### Fixed

- **CORE-15**: `InferenceClient._http_error` now parses the OpenAI-compatible
  error envelope `{"error": {"code": ..., "message": ...}}` in addition to the
  legacy FastAPI `{"detail": ...}` shape. Against the jarvis-inference gateway
  (which emits the OpenAI shape), `error_code` was previously always `None`,
  so `QUEUE_TIMEOUT`/`QUEUE_FULL` queue-admission retries never fired.
- **CORE-16**: token accounting is now robust against misbehaving provider
  usage reports. Negative or non-numeric provider fields are sanitized to
  zero, an all-zero usage mapping is treated as absent so the caller's
  estimate fallback applies instead of recording zero tokens, cached input
  tokens are clamped to the input total, and a completed provider call is no
  longer discarded when post-call accounting fails (the estimated usage that
  the reservation validated is committed instead).
- **CORE-17**: `normalize_tool_call` treats the JSON literal `null` arguments
  string (emitted by several local OpenAI-compatible runtimes) as an empty
  argument mapping instead of raising `TypeError` and discarding the tool
  call.

## 0.18.2

### Fixed

- **CORE-7**: Streaming wall-clock deadline — added `stream_deadline` check in
  `stream()` loop, raises `InferenceClientError` if stream exceeds configured
  timeout, preventing infinite hangs on slow-drip streams.
- **CORE-8**: retryable flag actuation — modified retry condition in `_request()`
  to also retry when `error.retryable=True` (not just when
  `error.error_code in QUEUE_REJECTION_CODES`), so connection failures labeled
  retryable are actually retried.
- **CORE-10**: Ledger persistence — added `save()` and `load()` class methods to
  `TokenLedger` for JSON-based persistence of budget, entries, reservations,
  and usage events across process restarts.
- **ProviderHealth thread safety** — `ProviderHealth` now guards its counters
  and circuit state with a **re-entrant** lock; all properties (`state`,
  `score`) and methods (`record_success`, `record_failure`) are lock-protected.
  `score` reads `state` while holding the lock, so a plain `threading.Lock`
  self-deadlocked and hung every `ProviderPool.call()` — the full test suite
  (and the 85%-coverage CI gate) stalled forever. The lock is `RLock`, and a
  regression test asserts `score` completes.
- **CORE-18**: `IdempotencyLedger` is now thread-safe: the completed/in-flight
  check-then-add runs under a re-entrant lock, so two threads racing on the
  same key execute the side effect exactly once. `ProviderPool` mutations are
  lock-protected and it no longer converts `KeyboardInterrupt`/`SystemExit`
  into `RuntimeError("all configured providers failed")`.

## 0.18.0

### Performance

- **CORE-12**: `InferenceClient` now reuses persistent HTTP(S) connections
  instead of opening a fresh TCP+TLS handshake for every request. The new
  dependency-free `jarvis_core.http_keepalive.KeepAliveOpener` keeps a small
  pool (4 idle per host) of validated `http.client` connections: a pooled
  connection is reused only when the previous response was fully drained and
  the server has not half-closed it (non-blocking MSG_PEEK stale detection,
  as in urllib3). A reused connection that still dies with
  `RemoteDisconnected`/`BadStatusLine` before the server could read the
  request is retried exactly once on a fresh connection. Responses expose the
  full `urlopen` surface (`read`, SSE line iteration, `headers.get`,
  context-manager), HTTP >= 400 still raises `urllib.error.HTTPError`, and
  transport failures surface as `URLError` — so retry, error-mapping and
  stream behavior are unchanged. Injected openers keep working; set
  `INFERENCE_KEEPALIVE=0` to restore per-request connections.
- `InferenceClient.close()` releases pooled connections; stateless openers
  ignore it.

### Tests

- `tests/test_http_keepalive.py`: connection reuse, partially-consumed SSE
  stream discards the connection, `will_close` responses are not reused,
  HTTPError paths skip reuse, stale idle detection, one-time reuse-race
  retry, pool bounding + `close()`, and an end-to-end test proving a real
  HTTP/1.1 server sees one connection across four requests.

## 0.17.4

### Reliability

- `TokenLedger.record()` no longer leaks a reservation when commit-time validation raises `BudgetExceeded`; the hold is refunded automatically so one failed `record()` cannot permanently shrink the run or agent budget.
- `InferenceClient` caps every retry sleep (`retry_sleep_cap_seconds`, default 30) and enforces a total retry deadline (`retry_deadline_seconds`, default 60), so an upstream `Retry-After: 86400` can no longer block a caller for a day.
- `InferenceClient` rejects `model` and `stream` in caller options with a clear `TypeError` instead of silently letting options corrupt the transport contract or target model.
- `normalize_tool_call()` now decodes OpenAI's on-the-wire JSON-string tool-call arguments into a mapping instead of raising `TypeError`; malformed JSON and non-object JSON raise a descriptive `TypeError`.
- `InferenceConfig` validates the new retry bounds (`retry_sleep_cap_seconds >= 0`, `retry_deadline_seconds > 0`) at construction time.

### Tests

- Regression coverage: `record()` refund-on-failure, capped retry sleeps, deadline-terminated retries, options transport guard, JSON-string tool-call decoding (valid, empty, malformed, and non-object payloads).

## 0.17.3

### Reliability

- Retry only explicit `QUEUE_TIMEOUT` and `QUEUE_FULL` HTTP rejections, which indicate the gateway did not admit generation.
- Honor `Retry-After` and apply bounded jitter; cap the retry budget at three and keep ambiguous transport, 408, 504, and streaming read failures non-retryable even if an upstream body says otherwise.
- Expose structured inference error codes and retry metadata on `InferenceClientError`.
- Convert structured SSE error frames into `InferenceClientError` and keep all post-admission stream failures non-retryable.

### Tests

- Verify one bounded retry for explicit queue rejection and prove the retry budget cannot loop indefinitely.


## 0.17.2

### Reliability

- Mark non-streaming inference timeouts as non-retryable when request admission is ambiguous, preventing duplicate expensive generations in consumers.
- Preserve retryability for clear connection failures and explicitly retryable HTTP status codes.

### Tests

- Add regression coverage for non-streaming read timeouts.


## 0.17.1

### Fixes

- Treat HTTP 408/504 and ambiguous transport timeouts as non-retryable so consumers do not replay potentially admitted inference generations.
- Ensure stream cancellation closes the underlying HTTP response.

### Tests

- Cover timeout single-attempt behavior, HTTP retry classification and stream cancellation cleanup.


## 0.17.0

### Features

- Add a dependency-free shared inference gateway client for endpoint configuration, bearer authentication, model discovery, capabilities, chat completions, SSE streaming, and embeddings.
- Normalize HTTP and transport failures with status, request ID, and retryability metadata; deliberately avoid automatic retries for potentially expensive inference requests.
- Export the client and configuration types from the top-level package.

### Tests

- Cover configuration precedence, endpoint/auth headers, model discovery, completion payloads, streaming, and retryable HTTP failures.

## 0.16.2

### Features

- Add transport-neutral protocol compatibility primitives for Agent Protocol, Inference Protocol, and event schema versioning.
- Add protocol range overlap and capability validation helpers.


## 0.16.1

### Features

- Add provider-neutral cost-aware local/cheap/frontier tier routing.
- Add bounded failure-budget escalation from local to cheap and frontier tiers.
- Add cheapest eligible model selection using input, cached-input and output cost estimates.
- Add verification requirements for elevated-risk and security-sensitive routing decisions.
- Keep provider SDKs, credentials, pricing configuration and execution adapters outside Core.

### Documentation

- Document the local-first hybrid routing policy and tier ownership.
- Align README and PyPI project documentation with the new routing primitives.

### Maintenance

- Format the new routing implementation and tests with the repository's Black configuration.
- Bump the package version to 0.16.1.

## 0.16.0

### Features

- Centralize empirical route calibration as a provider-neutral Core primitive.
- Add runtime/benchmark observation metadata for quality, cache usage, source and timestamp.
- Add 30-day recency weighting, minimum sample safeguards and configurable quality floors.
- Keep cost, latency, correctness and tool failures in one reusable route utility score.
- Preserve compatibility with existing route observations and downstream consumers.

### Architecture

- `jarvis-core` owns the reusable calibration algorithm and observation contract.
- AI Stack owns model execution, provider telemetry and persistence adapters.
- Jarvis owns real workload definitions and task-level evaluation.
- Downstream repositories must reuse Core calibration rather than maintain a second routing algorithm.

## 0.15.0

### Features

- Add token-efficient agent runtime primitives for bounded context and model usage.
- Add context budgeting across stable instructions, task state, evidence and history.
- Add deterministic context compilation with deduplication and relevance ranking.
- Add an agent state ledger for inspected files, executed commands, failures and decisions to avoid repeated work.
- Add provider-neutral usage and cost accounting, including cache-aware token accounting.
- Add route budgets and adaptive model routing based on task complexity, risk and uncertainty.
- Add request token estimation before model execution.

### Architecture

- Keep token-efficiency policy and accounting provider-neutral in Core.
- Keep provider SDKs, transports, credentials and deployment-specific routing outside Core.
- Reuse existing context compaction, artifact handling, escalation and reliability primitives instead of duplicating them.
- Enable consumers to combine deterministic tooling, local models and cloud models while minimizing unnecessary model context.

### Documentation

- Document the token-efficient runtime capabilities and release in the README.

## 0.14.0

### Features

- Add provider-neutral background-process handles and lifecycle states.
- Add live steering and checkpoint contracts for pause/resume/cancel/redirect/rewind controls.
- Add deterministic checkpoint identities and a helper for translating real execution observations into Core evidence.

### Architecture

- Keep execution meaning and evidence semantics in Core while leaving process spawning, OS isolation, persistence and provider integrations to Core consumers.
- Treat real command and test observations as evidence inputs; model prose remains non-authoritative.

## 0.13.0

### Features

- Add provider-neutral capability and approval primitives for shared agent runtimes.
- Add portable sandbox requirements and a consumer-owned `SandboxExecutor` protocol.
- Keep platform enforcement in consumers while making capability, approval and isolation semantics common Core contracts.

### Architecture

- Establish Core as the common agent brain: contracts and policy semantics live here; CLI/server execution adapters remain consumer-owned.
- Avoid duplicating execution-state semantics: the existing autonomous execution lifecycle remains the canonical shared state machine.

## 0.12.0

### Features

- Extend the provider-neutral model boundary with reusable usage, tool-call and response normalization helpers.
- Export the normalization helpers from the public Core API so independent agent applications can share canonical model semantics.
- Keep the provider contract dependency-free and suitable for any application or integration.

### Architecture

- Core owns provider-neutral contracts and reusable runtime primitives only.
- Provider SDKs, HTTP transports, credentials, persistence, user interfaces, deployment and operating-system enforcement remain outside Core.
- Core documentation is standalone and does not depend on or name downstream/private applications.
